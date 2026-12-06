"""Run Game Vision on its own: python run.py, then open http://127.0.0.1:5000/vision

Without an LLM router the "AI Jam" button is disabled; all four webcam modes work.
"""
from flask import Flask

from vision import mount_vision

app = Flask(__name__)
mount_vision(app, router=None)

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000)
