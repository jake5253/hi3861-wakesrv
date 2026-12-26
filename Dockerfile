# Plain container for hi3861-wakesrv (the Home Assistant add-on has its own
# Dockerfile in hi3861-wakesrv/). Needs no packages beyond Python.
FROM python:3.13-alpine
COPY hi3861-wakesrv/hi3861-wakesrv.py /usr/local/bin/hi3861-wakesrv
RUN chmod 755 /usr/local/bin/hi3861-wakesrv && hi3861-wakesrv --self-test
USER nobody
# 18675/tcp keepalive link, 18675/udp + 9263/udp config step, 8763/tcp control
EXPOSE 18675/tcp 18675/udp 9263/udp 8763/tcp
ENTRYPOINT ["hi3861-wakesrv"]
CMD ["--bind", "0.0.0.0", "--control", "0.0.0.0:8763"]
