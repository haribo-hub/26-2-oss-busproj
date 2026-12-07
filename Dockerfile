FROM python:3.14.4-slim
WORKDIR /app
COPY requirements-model.txt .
RUN pip install --no-cache-dir -r requirements-model.txt
COPY src/ src/
COPY models/b6/a12_conditions.joblib models/b6/a12_conditions.joblib
CMD ["python", "-m", "src.run_live", "--output", "/public/latest.json"]
