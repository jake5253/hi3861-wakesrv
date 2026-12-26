ARG BUILD_FROM
FROM $BUILD_FROM
RUN apk add --no-cache python3
COPY hi3861-wakesrv.py /usr/bin/hi3861-wakesrv
COPY run.sh /run.sh
RUN chmod 755 /usr/bin/hi3861-wakesrv /run.sh && hi3861-wakesrv --self-test
CMD ["/run.sh"]
