FROM python:3.14.4-slim
WORKDIR /app
COPY requirements-model.txt .
RUN pip install --no-cache-dir -r requirements-model.txt
COPY src/ src/
COPY models/b2/seat_model.joblib models/b2/seat_model.joblib
CMD ["python", "-m", "src.run_live", "--output", "/public/latest.json"]
