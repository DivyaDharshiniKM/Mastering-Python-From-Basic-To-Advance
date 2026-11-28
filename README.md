# Leave Manager (Flask)

## Run
    pip install -r requirements.txt
    python app.py
Open http://127.0.0.1:5000

## Accounts
Employees click **Create an account** on the login page.
The manager signs in with `manager` / `manager123`.

Unlock a blocked account: `python app.py unlock USERNAME`
Reset all data: stop the app and delete `leave_manager_accounts.db`.

## Files
- `app.py` - routes, login and session
- `leave_rules.py` - date validation, Sunday counting, overlap check
- `charts.py` - numbers for the dashboard charts
- `database.py` - SQLite tables and manager account
- `templates/`, `static/` - HTML and CSS

## Extra features
Withdraw a pending request, leave history with status filter, employee list with unblock, profile and password change.
