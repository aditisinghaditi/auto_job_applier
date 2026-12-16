from __future__ import annotations

from flask import Flask, request, jsonify, render_template
from flask_cors import CORS
import csv
from datetime import datetime
import os
import threading
import time

from modules import email_tracker

app = Flask(__name__)
CORS(app)

PATH = 'all excels/'
##> ------ Karthik Sarode : karthik.sarode23@gmail.com - UI for excel files ------
@app.route('/')
def home():
    """Displays the home page of the application."""
    return render_template('index.html')

@app.route('/applied-jobs', methods=['GET'])
def get_applied_jobs():
    '''
    Retrieves a list of applied jobs from the applications history CSV file.
    
    Returns a JSON response containing a list of jobs, each with details such as 
    Job ID, Title, Company, HR Name, HR Link, Job Link, External Job link, and Date Applied.
    
    If the CSV file is not found, returns a 404 error with a relevant message.
    If any other exception occurs, returns a 500 error with the exception message.
    '''

    try:
        jobs = []
        statuses = email_tracker.load_status()["jobs"]
        with open(PATH + 'all_applied_applications_history.csv', 'r', encoding='utf-8') as file:
            reader = csv.DictReader(file)
            for row in reader:
                jobs.append({
                    'Job_ID': row['Job ID'],
                    'Title': row['Title'],
                    'Company': row['Company'],
                    'HR_Name': row['HR Name'],
                    'HR_Link': row['HR Link'],
                    'Job_Link': row['Job Link'],
                    'External_Job_link': row['External Job link'],
                    'Date_Applied': row['Date Applied'],
                    'Status': statuses.get(row['Job ID'], {}).get('status', 'Applied'),
                    'Events': statuses.get(row['Job ID'], {}).get('events', [])[-5:],
                })
        return jsonify(jobs)
    except FileNotFoundError:
        return jsonify({"error": "No applications history found"}), 404
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/applied-jobs/<job_id>', methods=['PUT'])
def update_applied_date(job_id):
    """
    Updates the 'Date Applied' field of a job in the applications history CSV file.

    Args:
        job_id (str): The Job ID of the job to be updated.

    Returns:
        A JSON response with a message indicating success or failure of the update
        operation. If the job is not found, returns a 404 error with a relevant
        message. If any other exception occurs, returns a 500 error with the
        exception message.
    """
    try:
        data = []
        csvPath = PATH + 'all_applied_applications_history.csv'
        
        if not os.path.exists(csvPath):
            return jsonify({"error": f"CSV file not found at {csvPath}"}), 404
            
        # Read current CSV content
        with open(csvPath, 'r', encoding='utf-8') as file:
            reader = csv.DictReader(file)
            fieldNames = reader.fieldnames
            found = False
            for row in reader:
                if row['Job ID'] == job_id:
                    row['Date Applied'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
                    found = True
                data.append(row)
        
        if not found:
            return jsonify({"error": f"Job ID {job_id} not found"}), 404

        with open(csvPath, 'w', encoding='utf-8', newline='') as file:
            writer = csv.DictWriter(file, fieldnames=fieldNames)
            writer.writeheader()
            writer.writerows(data)
        
        return jsonify({"message": "Date Applied updated successfully"}), 200
    except Exception as e:
        print(f"Error updating applied date: {str(e)}")  # Debug log
        return jsonify({"error": str(e)}), 500

##<

# ------------------------------------------------------------------ email reply tracking (Aditi, 2026)
_sync_state = {"running": False, "last_error": None}


def _run_sync():
    _sync_state["running"] = True
    try:
        result = email_tracker.sync()
        _sync_state["last_error"] = result.get("error")
        return result
    except Exception as e:
        _sync_state["last_error"] = str(e)
        return {"error": str(e)}
    finally:
        _sync_state["running"] = False


@app.route('/sync-email', methods=['POST'])
def sync_email():
    result = _run_sync()
    return jsonify(result), (409 if result.get("error") == "A sync is already running." else 400 if "error" in result else 200)


@app.route('/sync-email', methods=['GET'])
def sync_email_state():
    data = email_tracker.load_status()
    return jsonify({"running": _sync_state["running"], "last_sync": data.get("last_sync"),
                    "last_result": data.get("last_result"), "last_error": _sync_state["last_error"]})


@app.route('/applied-jobs/<job_id>/status', methods=['PUT'])
def set_status(job_id):
    try:
        job = email_tracker.set_manual_status(job_id, (request.get_json(silent=True) or {}).get("status", ""))
        return jsonify(job)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400


def _auto_sync_loop(minutes):
    while True:
        _run_sync()
        time.sleep(minutes * 60)


if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5001))
    try:
        from config.settings import email_sync_interval_minutes as interval
    except ImportError:
        interval = 0
    # with debug=True Flask starts twice; only start the email loop in the serving process
    if interval > 0 and os.environ.get('WERKZEUG_RUN_MAIN') == 'true':
        threading.Thread(target=_auto_sync_loop, args=(interval,), daemon=True).start()
    app.run(debug=True, port=port)
