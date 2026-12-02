import os
import logging
from app import create_app

app = create_app()
logging.basicConfig(level=logging.INFO)

if __name__ == '__main__':
    app.run(debug=os.getenv("FLASK_DEBUG", "false").lower() == "true")
