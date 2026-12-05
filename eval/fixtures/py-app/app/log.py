import json
import sys


def log(level, message, **fields):
    sys.stderr.write(json.dumps({"level": level, "message": message, **fields}) + "\n")
