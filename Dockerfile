FROM python:3.13-alpine
WORKDIR /app
COPY verteiler.py geraete.json ./
USER nobody
CMD ["python", "verteiler.py"]
