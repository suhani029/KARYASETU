# KARYASETU - The Bridge to Smarter Work

KARYASETU is a web-based Digital Productivity and Workflow Management System for government offices. It replaces registers, spreadsheets and verbal follow-up with one workspace where tasks are assigned, tracked, reviewed and completed. After installation, it works fully offline.

Minor Project, B.Tech (Computer Science and Engineering), July - Dec 2026
Acropolis Institute of Technology and Research, Indore

## Features

- **Role-based access** for Admin, Officer, Employee and Reviewer
- **Account approval:** the Admin creates accounts, and every new sign-up stays blocked until the Admin approves it
- **Task management** with assignment, importance, deadline, search and filters
- **Structured workflow** with review, approval and return for correction
- **Automatic priority:** Critical, High, Medium or Low
- **Deadline alerts and notifications** inside the application
- **Document upload:** PDF, images, Word, Excel and TXT, up to 10 MB
- **Analytics** by task status, assignee and priority
- **Reports** in PDF, Excel and CSV
- **Workflow history and activity log** for traceability

## Technology Stack

| Layer | Technology |
|---|---|
| Frontend | HTML5, CSS3, Bootstrap 5, JavaScript, HTML5 Canvas |
| Backend | Python, Flask, Flask-Login, Werkzeug |
| Database | MySQL, MySQL Connector/Python |
| Reports | ReportLab (PDF), openpyxl (Excel) |
| Configuration | python-dotenv |

## Requirements

- Windows 10 or later (for `start.bat`)
- Python 3.10 or later
- MySQL Server 8.0
- A modern web browser

## Installation

1. Open a terminal in the project folder and install the packages. Internet is needed only for this step.

   ```
   py -m pip install -r requirements.txt
   ```

2. Make sure that `vendor/bootstrap.min.css` is present and that MySQL Server is running.

3. Run `start.bat`. On the first run it creates a `.env` file and opens it. Enter your MySQL details and save:

   ```
   DB_HOST=localhost
   DB_PORT=3306
   DB_USER=root
   DB_PASSWORD=your_mysql_password
   DB_NAME=karyasetu
   ```

   Leave the `SECRET_KEY` line as it is. The setup script generates the key.

4. Run `start.bat` again. It creates the database and tables, and asks for the first administrator's name, email and password.

5. Open http://127.0.0.1:5000 in the browser and sign in.

For later use, just run `start.bat`. To start the application without it, run `py setup.py` and then `py app.py`.

## User Roles

| Role | Main permissions |
|---|---|
| Admin | Manage users and departments, approve sign-ups, create tasks, mark approved tasks completed, view all records |
| Officer | Create and monitor tasks of own department, mark approved tasks completed |
| Employee | Start assigned tasks, upload documents, submit work for review |
| Reviewer | Review submitted tasks of own department, approve or return them |

A sign-up request always receives the Employee role. Officer, Reviewer and other Admin accounts are created by the Admin.

## Workflow

```
Assigned -> In Progress -> Submitted -> Under Review -> Approved -> Completed
                ^                            |
                |                            v
                +-------- Returned <---------+
```

1. An Admin or Officer creates a task and assigns it to an Employee.
2. The Employee starts the task, uploads documents and submits it.
3. The Reviewer approves the task or returns it with a reason.
4. The Admin or Officer marks the approved task as completed.


## Project Structure

```
KARYASETU/
|-- app.py              Flask routes and business logic
|-- setup.py            Database setup, upgrade and first Admin account
|-- schema.sql          Database tables and default data
|-- dashboard.html      Main workspace
|-- login.html          Sign-in page
|-- signup.html         Account request page
|-- script.js           Frontend logic and charts
|-- style.css           Styles
|-- requirements.txt    Python packages
|-- start.bat           Checks, setup and startup on Windows
|-- .env.example        Sample configuration
|-- vendor/             Bootstrap file for offline use
|-- uploads/            Documents uploaded by users
```


## Security

- Passwords are stored as hashes, never as plain text.
- Roles and task access are checked on the server for every request.
- SQL queries use parameters to prevent SQL injection.
- Uploaded files are checked for type and size.

## Limitations

- Notifications appear only inside the application, not by email or SMS.
- By default, it opens only on the computer where it is installed.
- Password change, password reset and date-wise reports are not yet available.
- CSRF protection, login-attempt limits and HTTPS are needed before use on a public network.

## Future Scope

- Email and SMS alerts
- Completion trends and date-wise reports
- Configurable approval stages
- Hindi interface and mobile access

