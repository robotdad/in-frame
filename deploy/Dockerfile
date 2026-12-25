FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/tmp
RUN pip install --no-cache-dir uvicorn==0.54.0
WORKDIR /app
COPY . .
USER 21001:21002
ENTRYPOINT ["python", "-B", "hosted.py"]
