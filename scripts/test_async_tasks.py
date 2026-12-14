                       
"""Test the new async task-based APIs."""
import requests, json, time

base = "http://127.0.0.1:8000/api/v1"

                         
print("=== Test Async Analyze ===")
r = requests.post(f"{base}/upload/exam/analyze", params={"paper": "B"})
print(f"  Status: {r.status_code}")
data = r.json()
print(f"  Task ID: {data.get('task_id')}")
print(f"  Message: {data.get('message')}")

                        
if data.get("task_id"):
    for i in range(5):
        time.sleep(3)
        r = requests.get(f"{base}/upload/tasks/{data['task_id']}")
        status = r.json()
        print(f"  [{i*3}s] Status={status['status']} Stage={status.get('current_stage')} Logs={len(status.get('logs',[]))}")
        if status["status"] in ("done", "error"):
            break

                   
print("\n=== Active Tasks ===")
r = requests.get(f"{base}/upload/tasks")
tasks = r.json().get("tasks", [])
for t in tasks:
    print(f"  {t['task_id']}: {t['task_type']} -> {t['status']} ({t.get('current_stage','')})")

                       
print("\n=== Test Async Grade ===")
r = requests.post(f"{base}/upload/grade", params={"paper": "B"})
print(f"  Status: {r.status_code}")
gdata = r.json()
print(f"  Task ID: {gdata.get('task_id')}")

if gdata.get("task_id"):
    time.sleep(3)
    r = requests.get(f"{base}/upload/tasks/{gdata['task_id']}")
    gs = r.json()
    print(f"  Status={gs['status']} Stage={gs.get('current_stage')} Logs={len(gs.get('logs',[]))}")

print("\n=== Done ===")
