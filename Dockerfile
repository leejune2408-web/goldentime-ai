# 골든타임 AI: 컨테이너 실행용
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 TZ=Asia/Seoul JAMGI_HOST=0.0.0.0 JAMGI_PORT=8765
RUN pip install --no-cache-dir "numpy<3" && useradd -m -u 1000 jamgi
WORKDIR /app
COPY app ./app
COPY jamgi ./jamgi
COPY web ./web
COPY data ./data
COPY models ./models
COPY scenarios ./scenarios
COPY tests ./tests
RUN mkdir -p out && chown -R jamgi:jamgi /app
USER jamgi
# 배포 전 점검(자동 시험)을 이미지 만들 때 돌려, 하나라도 실패하면 이미지가 만들어지지 않게 한다
RUN python3 tests/preflight.py
EXPOSE 8765
HEALTHCHECK --interval=60s --timeout=5s --start-period=60s CMD python3 -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8765/healthz',timeout=4)"
# 키(API 키·접속 코드)는 이미지에 넣지 않고 실행할 때 --env-file 로 넘긴다
CMD ["python3", "app/server.py"]
