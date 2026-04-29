"""
Payment Blueprint - Payment Processing, Penalty Computation
"""
from flask import Blueprint, render_template, request, jsonify, session
from datetime import datetime, timedelta
from dateutil.relativedelta import relativedelta

from models import get_db_connection
from utils import validate_numeric, validate_date, sanitize_input, log_activity, format_currency
from decorators import login_required

payment_bp = Blueprint('payment', __name__)

@payment_bp.route('/list')
@login_required
def payment_list():
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("""
        SELECT p.*, 
               l.amount as loan_amount, l.monthly_payment, l.monthly_penalty,
               b.first_name, b.last_name,
               u.full_name as processed_by_name
        FROM loan_payments p
        JOIN loans l ON p.loan_id = l.id
        JOIN borrowers b ON l.borrower_id = b.id
        LEFT JOIN users u ON p.processed_by = u.id
        ORDER BY p.payment_date DESC
        LIMIT 200
    """)
    payments = cursor.fetchall()
    cursor.close()
    conn.close()
    return render_template('payment/list.html', payments=payments)

@payment_bp.route('/create', methods=['POST'])
@login_required
def create_payment():
    data = request.get_json() if request.is_json else request.form
    
    loan_id = data.get('loan_id')
    amount = data.get('amount')
    payment_date = sanitize_input(data.get('payment_date', ''))
    payment_method = sanitize_input(data.get('payment_method', 'cash'))
    notes = sanitize_input(data.get('notes', ''))
    
    is_valid, msg = validate_numeric(loan_id, "Loan", allow_float=False, min_val=1)
    if not is_valid:
        return jsonify({'success': False, 'message': msg}), 400
    loan_id = int(msg)
    
    is_valid, msg = validate_numeric(amount, "Amount", min_val=1)
    if not is_valid:
        return jsonify({'success': False, 'message': msg}), 400
    amount = float(msg)
    
    is_valid, pdate = validate_date(payment_date, "Payment date")
    if not is_valid:
        return jsonify({'success': False, 'message': pdate}), 400
    
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    
    # Get loan details
    cursor.execute("""
        SELECT l.*, lp.penalty_rate
        FROM loans l
        JOIN loan_plans lp ON l.loan_plan_id = lp.id
        WHERE l.id = %s
    """, (loan_id,))
    loan = cursor.fetchone()
    
    if not loan:
        cursor.close()
        conn.close()
        return jsonify({'success': False, 'message': 'Loan not found.'}), 404
    
    if loan['status'] != 'active':
        cursor.close()
        conn.close()
        return jsonify({'success': False, 'message': 'Loan is not active.'}), 400
    
    # Calculate penalty if overdue
    penalty_amount = 0
    today = datetime.now().date()
    if isinstance(loan['maturity_date'], str):
        maturity_date = datetime.strptime(loan['maturity_date'], '%Y-%m-%d').date()
    else:
        maturity_date = loan['maturity_date']
    
    if today > maturity_date:
        days_overdue = (today - maturity_date).days
        penalty_rate = float(loan['penalty_rate']) / 100
        penalty_amount = float(loan['monthly_payment']) * penalty_rate * (days_overdue / 30)
        penalty_amount = round(penalty_amount, 2)
    
    total_payment = amount + penalty_amount
    new_balance = max(0, float(loan['remaining_balance']) - amount)
    
    # Determine new status
    new_status = loan['status']
    if new_balance <= 0:
        new_status = 'paid'
    
    cursor.execute("""
        INSERT INTO loan_payments (loan_id, amount, penalty_amount, total_payment, 
                                   payment_date, payment_method, notes, processed_by)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
    """, (loan_id, amount, penalty_amount, total_payment, pdate, payment_method, notes, session.get('user_id')))
    
    cursor.execute("""
        UPDATE loans 
        SET remaining_balance = %s, status = %s, updated_at = NOW() 
        WHERE id = %s
    """, (new_balance, new_status, loan_id))
    
    conn.commit()
    payment_id = cursor.lastrowid
    cursor.close()
    conn.close()
    
    log_activity(session.get('user_id'), 'PAYMENT_CREATED', 
                 f"Payment of {format_currency(amount)} for loan ID: {loan_id}", request.remote_addr)
    
    return jsonify({
        'success': True,
        'message': 'Payment recorded successfully.',
        'payment_id': payment_id,
        'penalty_amount': penalty_amount,
        'new_balance': round(new_balance, 2),
        'status': new_status
    })

@payment_bp.route('/overdue-alerts')
@login_required
def overdue_alerts():
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    
    today = datetime.now().strftime('%Y-%m-%d')
    cursor.execute("""
        SELECT l.*, 
               b.first_name, b.last_name, b.email, b.phone,
               lt.name as loan_type_name,
               lp.plan_name, lp.penalty_rate,
               DATEDIFF(%s, l.maturity_date) as days_overdue
        FROM loans l
        JOIN borrowers b ON l.borrower_id = b.id
        JOIN loan_types lt ON l.loan_type_id = lt.id
        JOIN loan_plans lp ON l.loan_plan_id = lp.id
        WHERE l.status = 'active' 
          AND l.maturity_date < %s
          AND l.remaining_balance > 0
        ORDER BY l.maturity_date ASC
    """, (today, today))
    
    overdue_loans = cursor.fetchall()
    
    # Calculate penalties for display
    for loan in overdue_loans:
        days_overdue = loan.get('days_overdue', 0)
        penalty_rate = float(loan['penalty_rate']) / 100
        loan['calculated_penalty'] = round(float(loan['monthly_payment']) * penalty_rate * (days_overdue / 30), 2)
    
    cursor.close()
    conn.close()
    return render_template('payment/overdue.html', overdue_loans=overdue_loans)

@payment_bp.route('/<int:payment_id>/reverse', methods=['POST'])
@login_required
def reverse_payment(payment_id):
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    
    cursor.execute("SELECT * FROM loan_payments WHERE id = %s", (payment_id,))
    payment = cursor.fetchone()
    
    if not payment:
        cursor.close()
        conn.close()
        return jsonify({'success': False, 'message': 'Payment not found.'}), 404
    
    # Reverse the payment
    cursor.execute("""
        UPDATE loans 
        SET remaining_balance = remaining_balance + %s, 
            status = 'active',
            updated_at = NOW()
        WHERE id = %s
    """, (payment['amount'], payment['loan_id']))
    
    cursor.execute("DELETE FROM loan_payments WHERE id = %s", (payment_id,))
    conn.commit()
    cursor.close()
    conn.close()
    
    log_activity(session.get('user_id'), 'PAYMENT_REVERSED', 
                 f"Reversed payment ID: {payment_id}", request.remote_addr)
    
    return jsonify({'success': True, 'message': 'Payment reversed successfully.'})

