import zipfile
import os

def create_deployment_zip():
    exclude = {'.git', '__pycache__', '.env', '.pyc', 'firebase-service.json'}
    
    with zipfile.ZipFile('deploy.zip', 'w', zipfile.ZIP_DEFLATED) as zipf:
        for root, dirs, files in os.walk('.'):
            dirs[:] = [d for d in dirs if d not in exclude]
            for file in files:
                if not any(ex in file for ex in exclude):
                    file_path = os.path.join(root, file)
                    arcname = os.path.relpath(file_path, '.')
                    # Use forward slashes
                    arcname = arcname.replace('\\', '/')
                    zipf.write(file_path, arcname)

create_deployment_zip()