"""
Simple HTTP Server for Admin Dashboard

This serves the admin dashboard HTML/JS files on a local port.
It's meant for development - in production, use nginx or similar.

Usage:
    python serve_admin.py [port]
    
Default port: 8080
Dashboard URL: http://localhost:8080
"""

import http.server
import socketserver
import os
import sys

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8080

# Get the admin directory path
ADMIN_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "admin")

class CORSHandler(http.server.SimpleHTTPRequestHandler):
    """HTTP handler with CORS support for development."""
    
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=ADMIN_DIR, **kwargs)
    
    def end_headers(self):
        # Add CORS headers
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        super().end_headers()
    
    def do_OPTIONS(self):
        self.send_response(200)
        self.end_headers()

def main():
    with socketserver.TCPServer(("", PORT), CORSHandler) as httpd:
        print("=" * 50)
        print("  Rasa Admin Dashboard Server")
        print("=" * 50)
        print(f"\n  Dashboard URL: http://localhost:{PORT}")
        print(f"  Serving from: {ADMIN_DIR}")
        print(f"\n  Press Ctrl+C to stop\n")
        print("=" * 50)
        
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\n\nShutting down...")
            httpd.shutdown()

if __name__ == "__main__":
    main()
