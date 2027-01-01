#!/bin/sh
SHTIL_IP=$(jq -r 'if .shtil_ip and .shtil_ip != "" then .shtil_ip else "192.168.2.101" end' /data/options.json)
SHTIL_PORT=$(jq -r '.shtil_port // 80' /data/options.json)
SHTIL_USER=$(jq -r 'if .shtil_user and .shtil_user != "" then .shtil_user else "user" end' /data/options.json)
SHTIL_PASS=$(jq -r 'if .shtil_password and .shtil_password != "" then .shtil_password else "password" end' /data/options.json)

AUTH_B64=$(printf "%s:%s" "$SHTIL_USER" "$SHTIL_PASS" | base64 | tr -d '\n')
AUTH_HEADER="Basic ${AUTH_B64}"

if [ -n "$SHTIL_USER" ] && [ -n "$SHTIL_PASS" ]; then
    AUTH_B64=$(printf "%s:%s" "$SHTIL_USER" "$SHTIL_PASS" | base64 | tr -d '\n')
    AUTH_HEADER="Basic ${AUTH_B64}"
else
    AUTH_HEADER="\$http_authorization"
fi

mkdir -p /run/nginx /etc/nginx/http.d

cat << EOF > /etc/nginx/http.d/default.conf
server {
    listen 8099;
    allow 172.30.32.2;
    deny all;

    location / {
        rewrite ^/$ /index.html break;
        proxy_pass http://${SHTIL_IP}:${SHTIL_PORT};
        proxy_http_version 1.1;

        proxy_pass_request_headers off;
        proxy_set_header Host ${SHTIL_IP};
        proxy_set_header User-Agent "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36";
        proxy_set_header Accept "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8";
        proxy_set_header Authorization "${AUTH_HEADER}";
        proxy_set_header Content-Type \$http_content_type;
        proxy_set_header Content-Length \$http_content_length;
        proxy_set_header Connection "close";

        proxy_pass_header WWW-Authenticate;
        proxy_redirect http://${SHTIL_IP}:${SHTIL_PORT}/ \$http_x_ingress_path/;
        proxy_redirect http://${SHTIL_IP}/ \$http_x_ingress_path/;
        proxy_redirect / \$http_x_ingress_path/;

        sub_filter_once off;
        sub_filter_types text/html text/css application/javascript text/javascript;
        sub_filter 'href="/' 'href="\$http_x_ingress_path/';
        sub_filter 'src="/' 'src="\$http_x_ingress_path/';
        sub_filter 'action="/' 'action="\$http_x_ingress_path/';
    }
}
EOF

echo "Запуск прокси Shtyl WEB Manager для ${SHTIL_IP}:${SHTIL_PORT}..."
exec nginx -g "daemon off;"
