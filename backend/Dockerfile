FROM python:3.11-slim

WORKDIR /opt/devloop/backend
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
ENV PYTHONUNBUFFERED=1
