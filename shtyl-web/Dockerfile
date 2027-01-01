FROM alpine:3.19
RUN apk add --no-cache python3 py3-requests py3-flask
COPY run.py /run.py
RUN chmod a+x /run.py
CMD [ "python3", "/run.py" ]
