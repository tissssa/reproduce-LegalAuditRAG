
import urllib.request
import urllib.parse
import json
import sys
import os

BASE_URL = "http://localhost:8007"
FILE_PATH = "PDPL.txt"

def main():
    print(f"Uploading {FILE_PATH}...")
    try:
        boundary = b"wL36Yn8afVp8Ag7AmP8qZ0SA4n1v9T"
        body = []
        
        # Add jurisdiction_hint
        body.append(b"--" + boundary)
        body.append(b'Content-Disposition: form-data; name="jurisdiction_hint"')
        body.append(b'')
        body.append(b'KSA')
        
        # Add language
        body.append(b"--" + boundary)
        body.append(b'Content-Disposition: form-data; name="language"')
        body.append(b'')
        body.append(b'en')
        
        # Add file
        with open(FILE_PATH, "rb") as f:
            file_content = f.read()
        
        body.append(b"--" + boundary)
        # Assuming file name is ASCII safe, otherwise encode header properly
        filename_bytes = FILE_PATH.encode('ascii') 
        body.append(b'Content-Disposition: form-data; name="file"; filename="' + filename_bytes + b'"')
        body.append(b'Content-Type: text/plain')
        body.append(b'')
        body.append(file_content) # Use raw bytes
        
        body.append(b"--" + boundary + b"--")
        body.append(b'')
        
        data = b"\r\n".join(body)
        
        req = urllib.request.Request(f"{BASE_URL}/upload", data=data)
        # Content-Type header must reflect the boundary
        # boundary parameter in header should NOT have leading hyphens
        req.add_header('Content-Type', f'multipart/form-data; boundary={boundary.decode("ascii")}')
        
        with urllib.request.urlopen(req) as response:
            resp_body = response.read()
            resp_json = json.loads(resp_body)
            session_id = resp_json.get("session_id")
            if not session_id:
                print("Error: No session_id in response")
                print(resp_json)
                sys.exit(1)
            print(f"Upload successful. Session ID: {session_id}")
            
            # Commit
            print(f"Committing session {session_id}...")
            # Commit uses path param
            req_commit = urllib.request.Request(f"{BASE_URL}/commit/{session_id}", method="POST")
            
            with urllib.request.urlopen(req_commit) as commit_resp:
                commit_body = commit_resp.read()
                commit_json = json.loads(commit_body)
                print("Commit successful. Response:")
                print(json.dumps(commit_json, indent=2))

    except Exception as e:
        print(f"Error: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)

if __name__ == "__main__":
    main()
