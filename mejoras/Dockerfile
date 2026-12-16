# Imagen de la API con el modelo. Se construye desde la raíz del repo (ver mejoras/docker-compose.yml)
FROM python:3.13-slim
WORKDIR /app
COPY mejoras/api/requirements.txt mejoras/api/requirements.txt
RUN pip install --no-cache-dir -r mejoras/api/requirements.txt
COPY mejoras/api/ mejoras/api/
COPY mejoras/models/ mejoras/models/
COPY gathering.py synthesize.py training.py contract.py testing.py ./
RUN useradd --create-home appuser
USER appuser
CMD ["python", "mejoras/api/app.py"]
