FROM alpine:3.19
RUN apk add --no-cache nginx jq
COPY run.sh /run.sh
RUN chmod a+x /run.sh
CMD [ "/run.sh" ]
