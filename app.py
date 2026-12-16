import os
import csv
import io
from datetime import date, datetime, timedelta
from functools import wraps

import mysql.connector
from flask import Flask, render_template, request, redirect, url_for, flash, jsonify, send_file, send_from_directory, abort
from flask.json.provider import DefaultJSONProvider
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename
from reportlab.lib.pagesizes import A4, landscape
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet
from dotenv import load_dotenv
from xml.sax.saxutils import escape

load_dotenv()

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, 'uploads')
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
ALLOWED_EXTENSIONS = {'pdf', 'png', 'jpg', 'jpeg', 'doc', 'docx', 'xls', 'xlsx', 'txt'}

class KaryasetuJSONProvider(DefaultJSONProvider):
    @staticmethod
    def default(value):
        if isinstance(value, (date, datetime)):
            return value.isoformat()
        return DefaultJSONProvider.default(value)


app = Flask(__name__, template_folder=BASE_DIR, static_folder=None)

# Flat-folder frontend: serve only the two public assets, never app.py or .env.
@app.get('/style.css')
def serve_stylesheet():
    return send_from_directory(BASE_DIR, 'style.css')

@app.get('/script.js')
def serve_javascript():
    return send_from_directory(BASE_DIR, 'script.js')

@app.get('/vendor/<path:filename>')
def serve_vendor_asset(filename):
    # Serve bundled frontend libraries locally for offline use.
    return send_from_directory(os.path.join(BASE_DIR, 'vendor'), filename)
app.json_provider_class = KaryasetuJSONProvider
app.json = KaryasetuJSONProvider(app)
app.config['SECRET_KEY'] = os.getenv('SECRET_KEY', 'change-this-secret-key-before-deployment')
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['MAX_CONTENT_LENGTH'] = 10 * 1024 * 1024
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'

login_manager = LoginManager(app)
login_manager.login_view = 'login'
login_manager.login_message = 'Please sign in to continue.'


def get_db():
    """Open a new MySQL connection for one operation."""
    return mysql.connector.connect(
        host=os.getenv('DB_HOST', 'localhost'),
        port=int(os.getenv('DB_PORT', '3306')),
        user=os.getenv('DB_USER', 'root'),
        password=os.getenv('DB_PASSWORD', ''),
        database=os.getenv('DB_NAME', 'karyasetu'),
        autocommit=False
    )


def query_one(sql, values=()):
    conn = get_db()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute(sql, values)
        return cur.fetchone()
    finally:
        cur.close()
        conn.close()


def query_all(sql, values=()):
    conn = get_db()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute(sql, values)
        return cur.fetchall()
    finally:
        cur.close()
        conn.close()


def execute(sql, values=()):
    conn = get_db()
    cur = conn.cursor()
    try:
        cur.execute(sql, values)
        conn.commit()
        return cur.lastrowid
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        conn.close()


class User(UserMixin):
    def __init__(self, row):
        self.id = row['user_id']
        self.name = row['full_name']
        self.email = row['email']
        self.role = row['role_name']
        self.department_id = row['department_id']
        self.department = row.get('department_name', '')
        self.active = row.get('is_active', 1)


@login_manager.user_loader
def load_user(user_id):
    row = query_one('''SELECT u.user_id, u.full_name, u.email, u.department_id, u.is_active,
                       r.role_name, d.department_name
                       FROM users u JOIN roles r ON u.role_id=r.role_id
                       LEFT JOIN departments d ON u.department_id=d.department_id
                       WHERE u.user_id=%s AND u.is_active=1''', (user_id,))
    return User(row) if row else None


def role_required(*roles):
    def decorator(func):
        @wraps(func)
        def wrapped(*args, **kwargs):
            if not current_user.is_authenticated:
                return login_manager.unauthorized()
            if current_user.role not in roles:
                if request.path.startswith('/api/'):
                    return jsonify({'error': 'You do not have permission to perform this action.'}), 403
                abort(403)
            return func(*args, **kwargs)
        return wrapped
    return decorator


def log_activity(action, description, task_id=None):
    execute('INSERT INTO activity_logs (user_id, task_id, action, description, ip_address) VALUES (%s,%s,%s,%s,%s)',
            (current_user.id, task_id, action, description, request.remote_addr))


def notify(user_id, task_id, title, message, kind='task'):
    execute('INSERT INTO notifications (user_id, task_id, title, message, notification_type) VALUES (%s,%s,%s,%s,%s)',
            (user_id, task_id, title, message, kind))


def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


def task_priority(deadline, importance, assigned_to):
    """Calculate priority from due date, importance and the assignee's open workload."""
    if isinstance(deadline, str):
        deadline = date.fromisoformat(deadline)
    days_left = (deadline - date.today()).days
    workload_row = query_one("SELECT COUNT(*) AS total, COALESCE(MAX(DATEDIFF(CURDATE(), created_at)),0) AS oldest_pending_days FROM tasks WHERE assigned_to=%s AND status NOT IN ('Completed','Approved')", (assigned_to,))
    workload = workload_row['total']
    pending_days = workload_row['oldest_pending_days']
    score = int(importance) * 2
    if pending_days >= 7:
        score += 2
    elif pending_days >= 3:
        score += 1
    if days_left <= 1:
        score += 4
    elif days_left <= 3:
        score += 3
    elif days_left <= 7:
        score += 1
    if workload >= 8:
        score += 2
    elif workload >= 5:
        score += 1
    if score >= 9:
        return 'Critical'
    if score >= 7:
        return 'High'
    if score >= 4:
        return 'Medium'
    return 'Low'


def task_access_sql():
    if current_user.role == 'Employee':
        return ' AND t.assigned_to=%s', (current_user.id,)
    if current_user.role == 'Reviewer':
        return " AND t.department_id=%s AND t.status IN ('Submitted','Under Review')", (current_user.department_id,)
    if current_user.role == 'Officer':
        return ' AND t.department_id=%s', (current_user.department_id,)
    return '', ()



def check_deadline_notifications():
    # Refresh calculated priority and create one reminder per task per day.
    today = date.today()
    active_tasks = query_all("SELECT task_id, deadline, importance, assigned_to, priority FROM tasks WHERE status NOT IN ('Completed','Approved')")
    for task in active_tasks:
        new_priority = task_priority(task['deadline'], task['importance'], task['assigned_to'])
        if new_priority != task['priority']:
            execute('UPDATE tasks SET priority=%s WHERE task_id=%s', (new_priority, task['task_id']))
    conn = get_db()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("SELECT task_id,title,created_by,assigned_to,deadline,status,deadline_notice_date FROM tasks WHERE status NOT IN ('Completed','Approved') AND deadline <= %s AND (deadline_notice_date IS NULL OR deadline_notice_date < %s)", (today + timedelta(days=2), today))
        due_tasks = cur.fetchall()
        for task in due_tasks:
            if task['deadline'] < today:
                title = 'Task is overdue'
                message = f"{task['title']} passed its deadline on {task['deadline']}."
            else:
                title = 'Task deadline approaching'
                message = f"{task['title']} is due on {task['deadline']}."
            cur.execute('INSERT INTO notifications (user_id,task_id,title,message,notification_type) VALUES (%s,%s,%s,%s,%s)', (task['assigned_to'], task['task_id'], title, message, 'deadline'))
            if task['created_by'] != task['assigned_to']:
                cur.execute('INSERT INTO notifications (user_id,task_id,title,message,notification_type) VALUES (%s,%s,%s,%s,%s)', (task['created_by'], task['task_id'], title, message, 'deadline'))
            cur.execute('UPDATE tasks SET deadline_notice_date=%s WHERE task_id=%s', (today, task['task_id']))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        conn.close()

def get_tasks():
    extra, params = task_access_sql()
    return query_all('''SELECT t.*, d.department_name, creator.full_name AS creator_name,
                        assignee.full_name AS assignee_name
                        FROM tasks t JOIN departments d ON t.department_id=d.department_id
                        JOIN users creator ON t.created_by=creator.user_id
                        JOIN users assignee ON t.assigned_to=assignee.user_id
                        WHERE 1=1''' + extra + ' ORDER BY t.created_at DESC', params)


@app.route('/')
def home():
    return redirect(url_for('dashboard') if current_user.is_authenticated else url_for('login'))


@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '')
        row = query_one('''SELECT u.user_id, u.full_name, u.email, u.password_hash, u.department_id,
                           u.is_active, r.role_name, d.department_name
                           FROM users u JOIN roles r ON u.role_id=r.role_id
                           LEFT JOIN departments d ON u.department_id=d.department_id
                           WHERE u.email=%s''', (email,))
        if row and row['is_active'] and check_password_hash(row['password_hash'], password):
            login_user(User(row))
            execute('UPDATE users SET last_login=NOW() WHERE user_id=%s', (row['user_id'],))
            log_activity('Login', 'Signed in to KARYASETU.')
            return redirect(url_for('dashboard'))
        if row and not row['is_active'] and check_password_hash(row['password_hash'], password):
            flash('Your account request is waiting for Admin approval. Please contact your administrator.', 'warning')
        else:
            flash('Email or password is incorrect.', 'error')
    return render_template('login.html')


@app.route('/signup', methods=['GET', 'POST'])
def signup():
    '''Public sign-up creates an inactive Employee account request; Admin must activate it.'''
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    departments = query_all('SELECT department_id, department_name FROM departments WHERE is_active=1 ORDER BY department_name')
    if request.method == 'POST':
        full_name = request.form.get('full_name', '').strip()
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '')
        department_id = request.form.get('department_id', '').strip()
        if len(full_name) < 2 or '@' not in email or len(password) < 8:
            flash('Enter a valid name and email. Password must contain at least 8 characters.', 'error')
            return render_template('signup.html', departments=departments)
        department = query_one('SELECT department_id FROM departments WHERE department_id=%s AND is_active=1', (department_id,))
        if not department:
            flash('Please select a valid department.', 'error')
            return render_template('signup.html', departments=departments)
        if query_one('SELECT user_id FROM users WHERE email=%s', (email,)):
            flash('An account with this email already exists. Please sign in or contact Admin.', 'error')
            return render_template('signup.html', departments=departments)
        employee_role = query_one("SELECT role_id FROM roles WHERE role_name='Employee'")
        if not employee_role:
            flash('Account registration is temporarily unavailable. Please contact Admin.', 'error')
            return render_template('signup.html', departments=departments)
        execute('''INSERT INTO users (full_name,email,password_hash,role_id,department_id,is_active)
                   VALUES (%s,%s,%s,%s,%s,0)''',
                (full_name, email, generate_password_hash(password), employee_role['role_id'], int(department_id)))
        flash('Your account request was submitted. An Admin must activate it before you can sign in.', 'success')
        return redirect(url_for('login'))
    return render_template('signup.html', departments=departments)


@app.route('/logout', methods=['POST'])
@login_required
def logout():
    log_activity('Logout', 'Signed out of KARYASETU.')
    logout_user()
    return redirect(url_for('login'))


@app.route('/dashboard')
@login_required
def dashboard():
    check_deadline_notifications()
    return render_template('dashboard.html')


@app.get('/api/me')
@login_required
def api_me():
    return jsonify({'id': current_user.id, 'name': current_user.name, 'email': current_user.email,
                    'role': current_user.role, 'department': current_user.department,
                    'department_id': current_user.department_id})


@app.get('/api/tasks')
@login_required
def api_tasks():
    check_deadline_notifications()
    return jsonify(get_tasks())


@app.post('/api/tasks')
@login_required
@role_required('Admin', 'Officer')
def api_create_task():
    data = request.get_json() or {}
    required = ['title', 'department_id', 'assigned_to', 'deadline']
    if any(not data.get(key) for key in required):
        return jsonify({'error': 'Please complete all required task fields.'}), 400
    title = str(data.get('title', '')).strip()
    if not title or len(title) > 200:
        return jsonify({'error': 'Task title must be between 1 and 200 characters.'}), 400
    try:
        department_id = int(data['department_id'])
        assigned_to = int(data['assigned_to'])
        importance = max(1, min(5, int(data.get('importance', 3))))
        deadline = date.fromisoformat(str(data['deadline']))
    except (TypeError, ValueError):
        return jsonify({'error': 'Please select a valid department, employee, importance and deadline.'}), 400
    if current_user.role == 'Officer' and department_id != current_user.department_id:
        return jsonify({'error': 'Officers can create tasks only in their own department.'}), 403
    assignee = query_one("SELECT user_id FROM users WHERE user_id=%s AND department_id=%s AND is_active=1", (assigned_to, department_id))
    if not assignee:
        return jsonify({'error': 'Choose an active user from the selected department.'}), 400
    priority = task_priority(deadline, importance, assigned_to)
    task_id = execute('''INSERT INTO tasks (title, description, department_id, created_by, assigned_to,
                       importance, priority, deadline, status)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,'Assigned')''',
                      (title, str(data.get('description', '')).strip(), department_id,
                       current_user.id, assigned_to, importance, priority, deadline))
    execute("INSERT INTO workflow_history (task_id, changed_by, old_status, new_status, remarks) VALUES (%s,%s,NULL,'Assigned','Task created and assigned.')", (task_id, current_user.id))
    notify(assigned_to, task_id, 'New task assigned', f"{title} has been assigned to you.")
    log_activity('Task created', f"Created task: {title}", task_id)
    return jsonify({'message': 'Task created successfully.', 'task_id': task_id}), 201


@app.patch('/api/tasks/<int:task_id>/status')
@login_required
def api_update_task_status(task_id):
    data = request.get_json() or {}
    new_status = data.get('status')
    allowed = {'In Progress', 'Submitted', 'Under Review', 'Approved', 'Completed', 'Returned'}
    if new_status not in allowed:
        return jsonify({'error': 'Invalid task status.'}), 400
    task = query_one('SELECT * FROM tasks WHERE task_id=%s', (task_id,))
    if not task or not can_access_task(task):
        return jsonify({'error': 'Task not found or access denied.'}), 404
    if current_user.role == 'Employee' and task['assigned_to'] != current_user.id:
        return jsonify({'error': 'You can update only tasks assigned to you.'}), 403
    if current_user.role == 'Officer' and task['department_id'] != current_user.department_id:
        return jsonify({'error': 'This task belongs to another department.'}), 403
    old_status = task['status']
    if current_user.role == 'Employee':
        valid = (old_status in {'Assigned', 'Returned'} and new_status == 'In Progress') or (old_status == 'In Progress' and new_status == 'Submitted')
        if task['assigned_to'] != current_user.id or not valid:
            return jsonify({'error': 'You can start an assigned task or submit a task that is in progress.'}), 403
    elif current_user.role == 'Reviewer':
        valid = (old_status == 'Submitted' and new_status == 'Under Review') or (old_status in {'Submitted', 'Under Review'} and new_status in {'Approved', 'Returned'})
        if not valid:
            return jsonify({'error': 'This task is not ready for reviewer action.'}), 403
    elif current_user.role == 'Officer':
        if task['department_id'] != current_user.department_id:
            return jsonify({'error': 'This task belongs to another department.'}), 403
        valid = old_status == 'Approved' and new_status == 'Completed'
        if not valid:
            return jsonify({'error': 'Only an approved task can be marked completed.'}), 403
    elif current_user.role == 'Admin':
        valid = (old_status == 'Approved' and new_status == 'Completed') or (old_status == 'Submitted' and new_status == 'Under Review') or (old_status in {'Submitted', 'Under Review'} and new_status in {'Approved', 'Returned'})
        if not valid:
            return jsonify({'error': 'The requested status change is not valid for this task.'}), 400
    remarks = data.get('remarks', '').strip()
    execute('UPDATE tasks SET status=%s, updated_at=NOW(), completed_at=%s WHERE task_id=%s',
            (new_status, datetime.now() if new_status == 'Completed' else None, task_id))
    execute('INSERT INTO workflow_history (task_id, changed_by, old_status, new_status, remarks) VALUES (%s,%s,%s,%s,%s)',
            (task_id, current_user.id, old_status, new_status, remarks))
    target = task['created_by'] if current_user.id != task['created_by'] else task['assigned_to']
    # The assignee gets a specific message below for these statuses, so avoid sending two.
    if not (target == task['assigned_to'] and new_status in {'Returned', 'Approved', 'Completed'}):
        notify(target, task_id, 'Task status updated', f"{task['title']} moved from {old_status} to {new_status}.", 'workflow')
    if new_status == 'Submitted':
        reviewers = query_all("SELECT u.user_id FROM users u JOIN roles r ON u.role_id=r.role_id WHERE r.role_name='Reviewer' AND u.department_id=%s AND u.is_active=1", (task['department_id'],))
        for reviewer in reviewers:
            notify(reviewer['user_id'], task_id, 'Task submitted for review', f"{task['title']} is ready for review.", 'workflow')
    if new_status == 'Returned':
        notify(task['assigned_to'], task_id, 'Task returned for correction', f"{task['title']} needs changes. {remarks}", 'workflow')
    if new_status in {'Approved', 'Completed'}:
        notify(task['assigned_to'], task_id, 'Task review update', f"{task['title']} is now {new_status}.", 'workflow')
    log_activity('Task status changed', f'{task["title"]}: {old_status} → {new_status}', task_id)
    return jsonify({'message': 'Task status updated.'})


def can_access_task(task):
    if current_user.role == 'Admin':
        return True
    if current_user.role == 'Officer':
        return task['department_id'] == current_user.department_id
    if current_user.role == 'Employee':
        return task['assigned_to'] == current_user.id
    return task['department_id'] == current_user.department_id and task['status'] in {'Submitted', 'Under Review', 'Approved'}


@app.get('/api/tasks/<int:task_id>/history')
@login_required
def api_task_history(task_id):
    task = query_one('SELECT * FROM tasks WHERE task_id=%s', (task_id,))
    if not task or not can_access_task(task):
        return jsonify({'error': 'Task not found or access denied.'}), 404
    rows = query_all('''SELECT h.*, u.full_name AS changed_by_name FROM workflow_history h
                        JOIN users u ON h.changed_by=u.user_id WHERE h.task_id=%s ORDER BY h.changed_at DESC''', (task_id,))
    return jsonify(rows)


@app.post('/api/tasks/<int:task_id>/documents')
@login_required
def api_upload_document(task_id):
    task = query_one('SELECT * FROM tasks WHERE task_id=%s', (task_id,))
    if not task or not can_access_task(task):
        return jsonify({'error': 'Task not found or access denied.'}), 404
    if current_user.role == 'Reviewer':
        return jsonify({'error': 'Reviewers cannot upload task documents.'}), 403
    if current_user.role == 'Employee' and task['assigned_to'] != current_user.id:
        return jsonify({'error': 'You can attach documents only to your assigned tasks.'}), 403
    file = request.files.get('file')
    if not file or not file.filename or not allowed_file(file.filename):
        return jsonify({'error': 'Choose a supported document (PDF, image, Word, Excel or TXT).'}), 400
    safe_name = secure_filename(file.filename)
    if '.' not in safe_name:
        # Names written fully in Hindi or another script lose their text here; keep the extension.
        safe_name = 'document.' + file.filename.rsplit('.', 1)[1].lower()
    stored_name = f"{task_id}_{datetime.now().strftime('%Y%m%d%H%M%S%f')}_{safe_name}"
    file.save(os.path.join(UPLOAD_FOLDER, stored_name))
    execute('INSERT INTO documents (task_id, uploaded_by, original_name, stored_name, file_type, file_size) VALUES (%s,%s,%s,%s,%s,%s)',
            (task_id, current_user.id, safe_name, stored_name, safe_name.rsplit('.', 1)[-1].lower(), os.path.getsize(os.path.join(UPLOAD_FOLDER, stored_name))))
    log_activity('Document uploaded', f'Uploaded {safe_name}', task_id)
    return jsonify({'message': 'Document uploaded successfully.'}), 201


@app.get('/api/tasks/<int:task_id>/documents')
@login_required
def api_task_documents(task_id):
    task = query_one('SELECT * FROM tasks WHERE task_id=%s', (task_id,))
    if not task or not can_access_task(task):
        return jsonify({'error': 'Task not found or access denied.'}), 404
    rows = query_all('''SELECT d.document_id, d.original_name, d.file_type, d.file_size, d.uploaded_at,
                        u.full_name AS uploaded_by FROM documents d JOIN users u ON d.uploaded_by=u.user_id
                        WHERE d.task_id=%s ORDER BY d.uploaded_at DESC''', (task_id,))
    return jsonify(rows)


@app.get('/documents/<int:document_id>')
@login_required
def download_document(document_id):
    row = query_one('SELECT * FROM documents WHERE document_id=%s', (document_id,))
    if not row:
        abort(404)
    task = query_one('SELECT * FROM tasks WHERE task_id=%s', (row['task_id'],))
    if not task or not can_access_task(task):
        abort(403)
    return send_file(os.path.join(UPLOAD_FOLDER, row['stored_name']), as_attachment=True, download_name=row['original_name'])


@app.patch('/api/profile')
@login_required
def api_update_profile():
    data = request.get_json() or {}
    name = data.get('full_name', '').strip()
    if len(name) < 2:
        return jsonify({'error': 'Enter a valid name.'}), 400
    execute('UPDATE users SET full_name=%s WHERE user_id=%s', (name, current_user.id))
    current_user.name = name
    log_activity('Profile updated', 'Updated account display name.')
    return jsonify({'message': 'Profile updated.', 'full_name': name})


@app.get('/api/users')
@login_required
@role_required('Admin', 'Officer')
def api_users():
    if current_user.role == 'Officer':
        rows = query_all('''SELECT u.user_id,u.full_name,u.email,u.department_id,u.is_active,d.department_name,r.role_name
                            FROM users u JOIN departments d ON u.department_id=d.department_id
                            JOIN roles r ON u.role_id=r.role_id WHERE u.department_id=%s ORDER BY u.full_name''', (current_user.department_id,))
    else:
        rows = query_all('''SELECT u.user_id,u.full_name,u.email,u.department_id,u.is_active,d.department_name,r.role_name
                            FROM users u JOIN departments d ON u.department_id=d.department_id
                            JOIN roles r ON u.role_id=r.role_id ORDER BY u.full_name''')
    return jsonify(rows)


@app.post('/api/users')
@login_required
@role_required('Admin')
def api_add_user():
    data = request.get_json() or {}
    if not all(data.get(k) for k in ['full_name', 'email', 'password', 'role_id', 'department_id']):
        return jsonify({'error': 'All user fields are required.'}), 400
    full_name = str(data['full_name']).strip()
    email = str(data['email']).strip().lower()
    password = str(data['password'])
    if len(full_name) < 2 or '@' not in email:
        return jsonify({'error': 'Enter a valid full name and email address.'}), 400
    if len(password) < 8:
        return jsonify({'error': 'Password must contain at least 8 characters.'}), 400
    try:
        role_id = int(data['role_id'])
        department_id = int(data['department_id'])
    except (TypeError, ValueError):
        return jsonify({'error': 'Select a valid role and department.'}), 400
    if not query_one('SELECT role_id FROM roles WHERE role_id=%s', (role_id,)) or not query_one('SELECT department_id FROM departments WHERE department_id=%s AND is_active=1', (department_id,)):
        return jsonify({'error': 'Select a valid role and department.'}), 400
    if query_one('SELECT user_id FROM users WHERE email=%s', (email,)):
        return jsonify({'error': 'An account with this email already exists.'}), 409
    user_id = execute('''INSERT INTO users (full_name,email,password_hash,role_id,department_id)
                         VALUES (%s,%s,%s,%s,%s)''',
                      (full_name, email, generate_password_hash(password), role_id, department_id))
    log_activity('User created', f"Created account for {full_name}.")
    return jsonify({'message': 'User account created.', 'user_id': user_id}), 201


@app.patch('/api/users/<int:user_id>/active')
@login_required
@role_required('Admin')
def api_toggle_user(user_id):
    data = request.get_json() or {}
    active = 1 if data.get('active') else 0
    if user_id == current_user.id and not active:
        return jsonify({'error': 'You cannot deactivate your own account.'}), 400
    execute('UPDATE users SET is_active=%s WHERE user_id=%s', (active, user_id))
    log_activity('User access changed', f'Account {user_id} active={bool(active)}.')
    return jsonify({'message': 'User access updated.', 'is_active': bool(active)})


@app.get('/api/departments')
@login_required
def api_departments():
    # Keep the dropdown usable even when an older database has no seeded departments.
    defaults = [
        ('Administration', 'General administration and office coordination'),
        ('Public Works', 'Public works and infrastructure'),
        ('Education', 'Education department'),
        ('Health', 'Health department'),
    ]
    conn = get_db()
    cur = conn.cursor()
    try:
        cur.executemany(
            'INSERT IGNORE INTO departments (department_name, description) VALUES (%s,%s)',
            defaults
        )
        conn.commit()
    finally:
        cur.close()
        conn.close()
    return jsonify(query_all('SELECT department_id, department_name FROM departments WHERE is_active=1 ORDER BY department_name'))


@app.post('/api/departments')
@login_required
@role_required('Admin')
def api_add_department():
    data = request.get_json() or {}
    name = data.get('department_name', '').strip()
    if not name:
        return jsonify({'error': 'Enter a department name.'}), 400
    if query_one('SELECT department_id FROM departments WHERE department_name=%s', (name,)):
        return jsonify({'error': 'This department already exists.'}), 409
    department_id = execute('INSERT INTO departments (department_name,description) VALUES (%s,%s)',
                            (name, data.get('description', '').strip()))
    log_activity('Department created', f'Created department {name}.')
    return jsonify({'message': 'Department created.', 'department_id': department_id}), 201


@app.get('/api/roles')
@login_required
@role_required('Admin')
def api_roles():
    # Seed the four supported roles if an older/incomplete database is missing them.
    conn = get_db()
    cur = conn.cursor()
    try:
        cur.executemany(
            'INSERT IGNORE INTO roles (role_name) VALUES (%s)',
            [('Admin',), ('Officer',), ('Employee',), ('Reviewer',)]
        )
        cur.execute(
            "UPDATE roles SET role_name=CASE LOWER(TRIM(role_name)) "
            "WHEN 'admin' THEN 'Admin' WHEN 'officer' THEN 'Officer' "
            "WHEN 'employee' THEN 'Employee' WHEN 'reviewer' THEN 'Reviewer' "
            "ELSE role_name END "
            "WHERE LOWER(TRIM(role_name)) IN ('admin','officer','employee','reviewer')"
        )
        conn.commit()
    finally:
        cur.close()
        conn.close()
    return jsonify(query_all('SELECT role_id, role_name FROM roles ORDER BY role_id'))


@app.get('/api/notifications')
@login_required
def api_notifications():
    rows = query_all('''SELECT notification_id,task_id,title,message,notification_type,is_read,created_at
                        FROM notifications WHERE user_id=%s ORDER BY created_at DESC LIMIT 100''', (current_user.id,))
    return jsonify(rows)


@app.patch('/api/notifications/read-all')
@login_required
def api_read_all():
    execute('UPDATE notifications SET is_read=1 WHERE user_id=%s', (current_user.id,))
    return jsonify({'message': 'Notifications marked as read.'})


@app.patch('/api/notifications/<int:notification_id>/read')
@login_required
def api_read_one(notification_id):
    execute('UPDATE notifications SET is_read=1 WHERE notification_id=%s AND user_id=%s', (notification_id, current_user.id))
    return jsonify({'message': 'Notification marked as read.'})


@app.get('/api/analytics')
@login_required
def api_analytics():
    tasks = get_tasks()
    total = len(tasks)
    completed = sum(1 for t in tasks if t['status'] == 'Completed')
    overdue = sum(1 for t in tasks if t['status'] not in {'Completed', 'Approved'} and t['deadline'] < date.today())
    open_count = total - completed
    by_status = {}
    by_priority = {}
    by_person = {}
    for task in tasks:
        by_status[task['status']] = by_status.get(task['status'], 0) + 1
        by_priority[task['priority']] = by_priority.get(task['priority'], 0) + 1
        if task['status'] not in {'Completed', 'Approved'}:
            by_person[task['assignee_name']] = by_person.get(task['assignee_name'], 0) + 1
    people = query_one('SELECT COUNT(*) AS total FROM users WHERE is_active=1' + (' AND department_id=%s' if current_user.role == 'Officer' else ''), (current_user.department_id,) if current_user.role == 'Officer' else ())['total']
    return jsonify({'total': total, 'completed': completed, 'pending': open_count, 'overdue': overdue,
                    'completion_rate': round(completed * 100 / total) if total else 0,
                    'people': people, 'by_status': by_status, 'by_priority': by_priority, 'by_person': by_person})


def filtered_report_tasks():
    tasks = get_tasks()
    status = request.args.get('status')
    if status:
        tasks = [task for task in tasks if task['status'] == status]
    elif request.args.get('open') == '1':
        tasks = [task for task in tasks if task['status'] not in {'Completed', 'Approved'}]
    return tasks


@app.get('/reports/tasks.csv')
@login_required
def report_csv():
    tasks = filtered_report_tasks()
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(['Task ID', 'Title', 'Department', 'Created By', 'Assigned To', 'Priority', 'Deadline', 'Status'])
    for t in tasks:
        writer.writerow([t['task_id'], t['title'], t['department_name'], t['creator_name'], t['assignee_name'], t['priority'], t['deadline'], t['status']])
    mem = io.BytesIO(('\ufeff' + output.getvalue()).encode('utf-8'))
    mem.seek(0)
    return send_file(mem, mimetype='text/csv', as_attachment=True, download_name='karyasetu-task-report.csv')


@app.get('/reports/tasks.xlsx')
@login_required
def report_xlsx():
    from openpyxl import Workbook
    from openpyxl.styles import Font
    tasks = filtered_report_tasks()
    wb = Workbook()
    ws = wb.active
    ws.title = 'Task Report'
    ws.append(['Task ID', 'Title', 'Department', 'Created By', 'Assigned To', 'Priority', 'Deadline', 'Status'])
    for t in tasks:
        ws.append([t['task_id'], t['title'], t['department_name'], t['creator_name'], t['assignee_name'], t['priority'], str(t['deadline']), t['status']])
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for column in ws.columns:
        width = min(max(len(str(cell.value or '')) for cell in column) + 3, 40)
        ws.column_dimensions[column[0].column_letter].width = width
    mem = io.BytesIO()
    wb.save(mem)
    mem.seek(0)
    return send_file(mem, as_attachment=True, download_name='karyasetu-task-report.xlsx', mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


@app.get('/reports/tasks.pdf')
@login_required
def report_pdf():
    tasks = filtered_report_tasks()
    mem = io.BytesIO()
    doc = SimpleDocTemplate(mem, pagesize=landscape(A4), rightMargin=24, leftMargin=24, topMargin=28, bottomMargin=24)
    styles = getSampleStyleSheet()
    story = [Paragraph('KARYASETU - Task Report', styles['Title']), Spacer(1, 12)]
    data = [['ID', 'Task', 'Department', 'Assigned To', 'Priority', 'Deadline', 'Status']]
    for t in tasks:
        data.append([str(t['task_id']), Paragraph(escape(str(t['title'])), styles['BodyText']), t['department_name'], t['assignee_name'], t['priority'], str(t['deadline']), t['status']])
    table = Table(data, repeatRows=1, colWidths=[35, 180, 105, 105, 65, 75, 80])
    table.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#17324d')),('TEXTCOLOR',(0,0),(-1,0),colors.white),('FONTNAME',(0,0),(-1,0),'Helvetica-Bold'),('GRID',(0,0),(-1,-1),0.4,colors.HexColor('#d8e0e8')),('VALIGN',(0,0),(-1,-1),'TOP'),('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,colors.HexColor('#f4f7fa')]),('FONTSIZE',(0,0),(-1,-1),8),('PADDING',(0,0),(-1,-1),6)]))
    story.append(table)
    doc.build(story)
    mem.seek(0)
    return send_file(mem, as_attachment=True, download_name='karyasetu-task-report.pdf', mimetype='application/pdf')


@app.get('/api/activity')
@login_required
@role_required('Admin', 'Officer')
def api_activity():
    if current_user.role == 'Officer':
        rows = query_all('''SELECT a.*,u.full_name FROM activity_logs a JOIN users u ON a.user_id=u.user_id
                            WHERE u.department_id=%s ORDER BY a.created_at DESC LIMIT 100''', (current_user.department_id,))
    else:
        rows = query_all('''SELECT a.*,u.full_name FROM activity_logs a JOIN users u ON a.user_id=u.user_id
                            ORDER BY a.created_at DESC LIMIT 100''')
    return jsonify(rows)


@app.errorhandler(403)
def forbidden(_error):
    return '<h2>403 - Access denied</h2><p>You do not have permission to open this page.</p><p><a href="/dashboard">Back to workspace</a></p>', 403


@app.errorhandler(404)
def not_found(_error):
    return '<h2>404 - Page not found</h2><p>The requested page could not be found.</p><p><a href="/dashboard">Back to workspace</a></p>', 404


@app.errorhandler(413)
def file_too_large(_error):
    return jsonify({'error': 'The selected file is larger than 10 MB.'}), 413


if __name__ == '__main__':
    app.run(debug=os.getenv('FLASK_DEBUG', '0') == '1')
