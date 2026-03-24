FROM python:3.11-slim

RUN apt update && apt install -y bash nano git

WORKDIR /home

RUN pip install --no-cache-dir --upgrade pip

COPY ./requirements.txt .

RUN pip install --no-cache-dir -r requirements.txt