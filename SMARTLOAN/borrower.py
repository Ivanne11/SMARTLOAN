"""
Borrower Blueprint - Borrower Management
"""
from flask import Blueprint, render_template, request, jsonify, session

from models import get_db_connection
from utils import (validate_required, validate_name, validate_email, validate_phone,
                   validate_numeric, validate_date, sanitize_input, calculate_credit_score, log_activity)
from decorators import login_required

borrower_bp = Blueprint('borrower', __name__)

@borrower_bp.route('/list')
@login_required
def borrower_list():
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("""
        SELECT b.*, 
               COUNT(DISTINCT l.id) as total_loans,
               SUM(CASE WHEN l.status = 'active' THEN 1 ELSE 0 END) as active_loans
        FROM borrowers b
        LEFT JOIN loans l ON b.id = l.borrower_id
        GROUP BY b.id
        ORDER BY b.created_at DESC
    """)
    borrowers = cursor.fetchall()
    cursor.close()
    conn.close()
    return render_template('borrower/list.html', borrowers=borrowers)

@borrower_bp.route('/create', methods=['POST'])
@login_required
def create_borrower():
    data = request.get_json() if request.is_json else request.form
    
    first_name = sanitize_input(data.get('first_name', ''))
    last_name = sanitize_input(data.get('last_name', ''))
    middle_name = sanitize_input(data.get('middle_name', ''))
    email = sanitize_input(data.get('email', ''))
    phone = sanitize_input(data.get('phone', ''))
    address = sanitize_input(data.get('address', ''))
    date_of_birth = sanitize_input(data.get('date_of_birth', ''))
    employment_status = sanitize_input(data.get('employment_status', ''))
    employer = sanitize_input(data.get('employer', ''))
    monthly_income = data.get('monthly_income', 0)
    
    # Validation
    is_valid, msg = validate_name(first_name, "First name")
    if not is_valid:
        return jsonify({'success': False, 'message': msg}), 400
    
    is_valid, msg = validate_name(last_name, "Last name")
    if not is_valid:
        return jsonify({'success': False, 'message': msg}), 400
    
    is_valid, msg = validate_email(email)
    if not is_valid:
        return jsonify({'success': False, 'message': msg}), 400
    
    is_valid, msg = validate_phone(phone)
    if not is_valid:
        return jsonify({'success': False, 'message': msg}), 400
    
    is_valid, msg = validate_required(address, "Address")
    if not is_valid:
        return jsonify({'success': False, 'message': msg}), 400
    
    is_valid, dob = validate_date(date_of_birth, "Date of birth")
    if not is_valid:
        return jsonify({'success': False, 'message': dob}), 400
    
    is_valid, msg = validate_numeric(monthly_income, "Monthly income", min_val=0)
    if not is_valid:
        return jsonify({'success': False, 'message': msg}), 400
    monthly_income = msg
    
    conn = get_db_connection()
    cursor = conn.cursor()
    
    # Check for duplicate email
    cursor.execute("SELECT id FROM borrowers WHERE email = %s", (email,))
    if cursor.fetchone():
        cursor.close()
        conn.close()
        return jsonify({'success': False, 'message': 'Email already registered.'}), 400
    
    cursor.execute("""
        INSERT INTO borrowers (first_name, last_name, middle_name, email, phone, address, 
                               date_of_birth, employment_status, employer, monthly_income, created_by)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    """, (first_name, last_name, middle_name, email, phone, address, dob, 
          employment_status, employer, monthly_income, session.get('user_id')))
    
    conn.commit()
    borrower_id = cursor.lastrowid
    cursor.close()
    conn.close()
    
    log_activity(session.get('user_id'), 'BORROWER_CREATED', f"Created borrower: {first_name} {last_name}", request.remote_addr)
    
    return jsonify({'success': True, 'message': 'Borrower created successfully.', 'borrower_id': borrower_id})

@borrower_bp.route('/<int:borrower_id>')
@login_required
def get_borrower(borrower_id):
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    
    cursor.execute("SELECT * FROM borrowers WHERE id = %s", (borrower_id,))
    borrower = cursor.fetchone()
    
    if not borrower:
        cursor.close()
        conn.close()
        return jsonify({'success': False, 'message': 'Borrower not found.'}), 404
    
    # Get loan history
    cursor.execute("""
        SELECT l.*, lt.name as loan_type_name, lp.plan_name, lp.months
        FROM loans l
        JOIN loan_types lt ON l.loan_type_id = lt.id
        JOIN loan_plans lp ON l.loan_plan_id = lp.id
        WHERE l.borrower_id = %s
        ORDER BY l.created_at DESC
    """, (borrower_id,))
    loans = cursor.fetchall()
    
    # Calculate credit score
    borrower_data = {
        'monthly_income': borrower['monthly_income'],
        'employment_status': borrower['employment_status'],
        'active_loans': sum(1 for l in loans if l['status'] == 'active')
    }
    credit_score, risk_level = calculate_credit_score(borrower_data)
    
    cursor.close()
    conn.close()
    
    return jsonify({
        'success': True,
        'borrower': borrower,
        'loans': loans,
        'credit_score': credit_score,
        'risk_level': risk_level
    })

@borrower_bp.route('/<int:borrower_id>/update', methods=['POST'])
@login_required
def update_borrower(borrower_id):
    data = request.get_json() if request.is_json else request.form
    
    first_name = sanitize_input(data.get('first_name', ''))
    last_name = sanitize_input(data.get('last_name', ''))
    middle_name = sanitize_input(data.get('middle_name', ''))
    email = sanitize_input(data.get('email', ''))
    phone = sanitize_input(data.get('phone', ''))
    address = sanitize_input(data.get('address', ''))
    employment_status = sanitize_input(data.get('employment_status', ''))
    employer = sanitize_input(data.get('employer', ''))
    monthly_income = data.get('monthly_income', 0)
    
    is_valid, msg = validate_name(first_name, "First name")
    if not is_valid:
        return jsonify({'success': False, 'message': msg}), 400
    
    is_valid, msg = validate_name(last_name, "Last name")
    if not is_valid:
        return jsonify({'success': False, 'message': msg}), 400
    
    is_valid, msg = validate_email(email)
    if not is_valid:
        return jsonify({'success': False, 'message': msg}), 400
    
    is_valid, msg = validate_phone(phone)
    if not is_valid:
        return jsonify({'success': False, 'message': msg}), 400
    
    is_valid, msg = validate_numeric(monthly_income, "Monthly income", min_val=0)
    if not is_valid:
        return jsonify({'success': False, 'message': msg}), 400
    monthly_income = msg
    
    conn = get_db_connection()
    cursor = conn.cursor()
    
    cursor.execute("SELECT id FROM borrowers WHERE email = %s AND id != %s", (email, borrower_id))
    if cursor.fetchone():
        cursor.close()
        conn.close()
        return jsonify({'success': False, 'message': 'Email already in use.'}), 400
    
    cursor.execute("""
        UPDATE borrowers 
        SET first_name = %s, last_name = %s, middle_name = %s, email = %s, phone = %s,
            address = %s, employment_status = %s, employer = %s, monthly_income = %s, updated_at = NOW()
        WHERE id = %s
    """, (first_name, last_name, middle_name, email, phone, address, 
          employment_status, employer, monthly_income, borrower_id))
    
    conn.commit()
    cursor.close()
    conn.close()
    
    log_activity(session.get('user_id'), 'BORROWER_UPDATED', f"Updated borrower ID: {borrower_id}", request.remote_addr)
    
    return jsonify({'success': True, 'message': 'Borrower updated successfully.'})

@borrower_bp.route('/<int:borrower_id>/delete', methods=['POST'])
@login_required
def delete_borrower(borrower_id):
    conn = get_db_connection()
    cursor = conn.cursor()
    
    # Check if borrower has active loans
    cursor.execute("SELECT id FROM loans WHERE borrower_id = %s AND status = 'active'", (borrower_id,))
    if cursor.fetchone():
        cursor.close()
        conn.close()
        return jsonify({'success': False, 'message': 'Cannot delete borrower with active loans.'}), 400
    
    cursor.execute("DELETE FROM borrowers WHERE id = %s", (borrower_id,))
    conn.commit()
    cursor.close()
    conn.close()
    
    log_activity(session.get('user_id'), 'BORROWER_DELETED', f"Deleted borrower ID: {borrower_id}", request.remote_addr)
    
    return jsonify({'success': True, 'message': 'Borrower deleted successfully.'})

