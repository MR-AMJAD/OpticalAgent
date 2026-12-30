import sys

from .server import main

if __name__ == "__main__":           # a worker process of a simulation imports this file and must not start a server
    sys.exit(main())
