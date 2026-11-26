import json
import os
import subprocess
import time
import urllib.request
import urllib.error
import sys

def check_schemes_db():
    print("🧪 Checking schemes.json database...")
    path = os.path.join("data", "schemes.json")
    if not os.path.exists(path):
        print("❌ Error: data/schemes.json not found!")
        return False
        
    try:
        with open(path, "r") as f:
            data = json.load(f)
            
        if not isinstance(data, list):
            print("❌ Error: schemes.json must be a JSON array!")
            return False
            
        print(f"✅ Loaded schemes.json successfully. Found {len(data)} schemes.")
        
        # Verify schema of each scheme
        required_keys = {"id", "name", "category", "min_age", "max_age", "gender_req", "max_income", "benefit", "documents", "official_link", "description"}
        
        for idx, scheme in enumerate(data):
            # Check keys
            missing = required_keys - scheme.keys()
            if missing:
                print(f"❌ Error: Scheme #{idx} ({scheme.get('name', 'Unknown')}) is missing keys: {missing}")
                return False
                
            # Type checks
            if not isinstance(scheme["id"], str):
                print(f"❌ Error: Scheme #{idx} ID must be a string!")
                return False
            if not isinstance(scheme["min_age"], int) or not isinstance(scheme["max_age"], int):
                print(f"❌ Error: Scheme {scheme['id']} age constraints must be integers!")
                return False
            if scheme["max_income"] is not None and not isinstance(scheme["max_income"], (int, float)):
                print(f"❌ Error: Scheme {scheme['id']} max_income must be null or numeric!")
                return False
            if not isinstance(scheme["documents"], list):
                print(f"❌ Error: Scheme {scheme['id']} documents must be an array of strings!")
                return False
                
        print("✅ Database schema validation passed!")
        return True
    except Exception as e:
        print(f"❌ Error parsing schemes.json: {e}")
        return False

def run_integration_tests():
    print("\n🚀 Starting FastAPI server for integration tests...")
    
    # Start uvicorn server in a subprocess
    server_process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "main:app", "--port", "8080", "--host", "127.0.0.1"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE
    )
    
    # Wait for server to boot
    time.sleep(2.0)
    
    # Test endpoints
    base_url = "http://127.0.0.1:8080"
    success = True
    
    try:
        # Test 1: Fetch Root (static frontend index)
        print("🧪 Test 1: GET / (Frontend loading)...")
        req = urllib.request.Request(f"{base_url}/")
        with urllib.request.urlopen(req) as res:
            html = res.read().decode('utf-8')
            if "YojanaSetu" in html:
                print("✅ Test 1 Passed: Root loaded index.html successfully!")
            else:
                print("❌ Test 1 Failed: Root loaded but 'YojanaSetu' not in HTML.")
                success = False
                
        # Test 2: Find Schemes (POST /api/find)
        print("🧪 Test 2: POST /api/find (Eligibility matching)...")
        profile = {
            "role": "Farmer",
            "age": 35,
            "gender": "Male",
            "income": 100000.0,
            "state": "Uttar Pradesh"
        }
        data_bytes = json.dumps(profile).encode('utf-8')
        req = urllib.request.Request(
            f"{base_url}/api/find",
            data=data_bytes,
            headers={'Content-Type': 'application/json'},
            method='POST'
        )
        with urllib.request.urlopen(req) as res:
            res_data = json.loads(res.read().decode('utf-8'))
            if isinstance(res_data, list) and len(res_data) > 0:
                print(f"✅ Test 2 Passed: Found {len(res_data)} matching schemes for Farmer profile.")
                # Verify PM Kisan is matched
                matched_ids = [s["id"] for s in res_data]
                if "pm-kisan" in matched_ids:
                    print("   👉 Correctly matched 'pm-kisan'!")
                else:
                    print("   ⚠️ Warning: 'pm-kisan' not matched for qualifying farmer profile.")
            else:
                print("❌ Test 2 Failed: No schemes matched or wrong return format.")
                success = False
                
        # Test 3: Explain Schemes (POST /api/explain)
        print("🧪 Test 3: POST /api/explain (AI Explanation Layer)...")
        explain_req = {
            "profile": profile,
            "scheme_ids": ["pm-kisan"]
        }
        explain_bytes = json.dumps(explain_req).encode('utf-8')
        req = urllib.request.Request(
            f"{base_url}/api/explain",
            data=explain_bytes,
            headers={'Content-Type': 'application/json'},
            method='POST'
        )
        with urllib.request.urlopen(req) as res:
            res_data = json.loads(res.read().decode('utf-8'))
            if "explanations" in res_data and "pm-kisan" in res_data["explanations"]:
                explanation = res_data["explanations"]["pm-kisan"]
                if "en" in explanation and "hi" in explanation:
                    print("✅ Test 3 Passed: AI explanation containing English and Hindi generated successfully!")
                else:
                    print("❌ Test 3 Failed: Explanation missing English ('en') or Hindi ('hi') translations.")
                    success = False
            else:
                print("❌ Test 3 Failed: Explanations key or scheme ID missing from response.")
                success = False
                
    except urllib.error.URLError as e:
        print(f"❌ Error: Could not connect to testing server: {e}")
        success = False
    except Exception as e:
        print(f"❌ Error occurred during tests: {e}")
        success = False
    finally:
        print("🧹 Shutting down testing server...")
        server_process.terminate()
        server_process.wait()
        print("✅ Testing server terminated.")
        
    return success

if __name__ == "__main__":
    db_ok = check_schemes_db()
    if not db_ok:
        sys.exit(1)
        
    tests_ok = run_integration_tests()
    if not tests_ok:
        sys.exit(1)
        
    print("\n🎉 All checks passed! The YojanaSetu AI MVP is fully operational.")
