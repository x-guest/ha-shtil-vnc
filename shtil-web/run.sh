#!/bin/sh
SHTIL_IP=$(jq -r '.shtil_ip // "192.168.2.101"' /data/options.json)
SHTIL_PORT=$(jq -r '.shtil_port // 80' /data/options.json)

mkdir -p /run/nginx /etc/nginx/http.d

cat << EOF > /etc/nginx/http.d/default.conf
server {
    listen 8099;
    allow 172.30.32.2;
    deny all;

    location / {
        proxy_pass http://${SHTIL_IP}:${SHTIL_PORT};
        proxy_http_version 1.1;
        proxy_set_header Host ${SHTIL_IP};
        proxy_set_header Referer http://${SHTIL_IP}/;
        proxy_set_header Accept-Encoding "";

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
