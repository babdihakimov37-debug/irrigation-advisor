FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt pyproject.toml ./
RUN pip install --no-cache-dir -r requirements.txt
COPY src ./src
COPY migrations ./migrations
COPY config ./config
COPY sql ./sql
RUN pip install --no-cache-dir --no-deps -e .
ENV PYTHONUNBUFFERED=1
CMD ["python", "-m", "irrigation", "run"]
