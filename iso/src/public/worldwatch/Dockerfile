# World Watch feed helper: Python standard library + ffmpeg (for live antenna TV from an HDHomeRun)
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg procps && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY *.py *.html *.js /app/
USER nobody
EXPOSE 8790
CMD ["python", "/app/worldfeed.py"]
