"""Stop only a verified Pure Trajectory server, preserving its commitment."""
import json
import urllib.request

URL = "http://127.0.0.1:8741"

if __name__ == "__main__":
    try:
        with urllib.request.urlopen(URL + "/api/health", timeout=3) as response:
            if json.load(response).get("application") != "pure-trajectory":
                raise RuntimeError("This port does not belong to Pure Trajectory.")
        with urllib.request.urlopen(URL + "/api/bootstrap", timeout=3) as response:
            token = json.load(response)["token"]
        request = urllib.request.Request(URL + "/api/shutdown", data=b"{}", headers={"Content-Type":"application/json", "X-Trajectory-Client":token})
        with urllib.request.urlopen(request, timeout=5) as response:
            print(json.load(response)["message"])
    except Exception as exc:
        print("Could not stop Pure Trajectory:", str(exc))
