FROM python:3-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN mkdir /data && chown 10001:10001 /data
COPY simulator/ simulator/
COPY worlds/ worlds/
COPY guide/ guide/
COPY examples/ examples/

USER 10001:10001
EXPOSE 8081 8084
CMD ["python", "-m", "simulator", "--db", "/data/worlds.sqlite3", "start", "--bind", "0.0.0.0", "--port", "8084"]
