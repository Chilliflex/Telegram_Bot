#!/usr/bin/env python3
# setup.py — One-time project setup
# Run: python setup.py

import os
import sys
import subprocess


def run(cmd, desc=""):
    print(f"\n{'─'*50}")
    if desc:
        print(f"  {desc}")
    print(f"  > {cmd}")
    print('─'*50)
    result = subprocess.run(cmd, shell=True)
    if result.returncode != 0:
        print(f"  ⚠️  Command finished with code {result.returncode}")
    return result.returncode


def main():
    print("\n" + "="*55)
    print("  🤖  AssistBot Setup")
    print("="*55)

    # Create directories
    dirs = [
        "data", "data/uploads", "data/arxiv_papers",
        "data/reports", "data/expenses", "logs"
    ]
    for d in dirs:
        os.makedirs(d, exist_ok=True)
        print(f"  ✅ Created: {d}/")

    # Check Python version
    if sys.version_info < (3, 10):
        print("  ❌ Python 3.10+ is required!")
        sys.exit(1)
    print(f"  ✅ Python {sys.version_info.major}.{sys.version_info.minor}")

    # Install requirements
    run("pip install -r requirements.txt", "Installing dependencies...")

    # Check .env
    if not os.path.exists(".env"):
        print("\n  ⚠️  .env file not found!")
        print("  Please create a .env file with your API keys.")
        print("  See the README.md for the template.")
    else:
        print("  ✅ .env file found")

    print("\n" + "="*55)
    print("  ✅  Setup complete!")
    print("="*55)
    print("\n  To start the bot, run:")
    print("    python main.py\n")


if __name__ == "__main__":
    main()
