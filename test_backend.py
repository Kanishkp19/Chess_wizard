#!/usr/bin/env python3
"""
Test script to verify backend API endpoints
"""
import subprocess
import time
import requests
import json
import sys

# Start backend in background
print("Starting backend server...")
backend_process = subprocess.Popen(
    ["uvicorn", "app.main:app", "--reload"],
    cwd="/Users/kanishk_pandey/Desktop/chess_wizard/backend",
    env={
        **subprocess.os.environ,
        "PYTHONUNBUFFERED": "1"
    },
    stdout=subprocess.PIPE,
    stderr=subprocess.STDOUT
)

# Wait for server to start
print("Waiting for backend to start...")
time.sleep(5)

try:
    # Test health endpoint
    print("\n1. Testing GET /health...")
    response = requests.get("http://localhost:8000/health")
    print(f"   Status: {response.status_code}")
    print(f"   Response: {response.json()}")
    
    # Test root endpoint
    print("\n2. Testing GET /...")
    response = requests.get("http://localhost:8000/")
    print(f"   Status: {response.status_code}")
    print(f"   Response: {response.json()}")
    
    # Test upload endpoint with sample PGN
    print("\n3. Testing POST /games/upload...")
    sample_pgn = """[Event "Test"]
[Site "?"]
[Date "2024.01.01"]
[Result "*"]

1. e4 e5 2. Nf3 Nc6"""
    
    response = requests.post(
        "http://localhost:8000/games/upload",
        json={"pgn": sample_pgn, "initial_fen": "startpos"},
        headers={"Content-Type": "application/json"}
    )
    print(f"   Status: {response.status_code}")
    data = response.json()
    print(f"   Response: {data}")
    
    if response.status_code == 200:
        game_id = data.get("game_id")
        print(f"\n✓ Game uploaded successfully with ID: {game_id}")
    else:
        print(f"✗ Failed to upload game: {data}")
        sys.exit(1)

finally:
    # Stop backend
    print("\n\nStopping backend server...")
    backend_process.terminate()
    backend_process.wait(timeout=5)
    print("✓ Backend stopped")
