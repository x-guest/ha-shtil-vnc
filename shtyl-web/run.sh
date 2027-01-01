#!/bin/sh
shtyl_IP=$(jq -r 'if .shtyl_ip and .shtyl_ip != "" then .shtyl_ip else "192.168.2.101" end' /data/options.json)
shtyl_PORT=$(jq -r '.shtyl_port // 80' /data/options.json)
shtyl_USER=$(jq -r 'if .shtyl_user and .shtyl_user != "" then .shtyl_user else "user" end' /data/options.json)
shtyl_PASS=$(jq -r 'if .shtyl_password and .shtyl_password != "" then .shtyl_password else "password" end' /data/options.json)

AUTH_B64=$(printf "%s:%s" "$shtyl_USER" "$shtyl_PASS" | base64 | tr -d '\n')
AUTH_HEADER="Basic ${AUTH_B64}"

if [ -n "$shtyl_USER" ] && [ -n "$shtyl_PASS" ]; then
    AUTH_B64=$(printf "%s:%s" "$shtyl_USER" "$shtyl_PASS" | base64 | tr -d '\n')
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
        proxy_pass http://${shtyl_IP}:${shtyl_PORT};
        proxy_http_version 1.1;

        proxy_pass_request_headers off;
        proxy_set_header Host ${shtyl_IP};
        proxy_set_header User-Agent "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36";
        proxy_set_header Accept "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8";
        proxy_set_header Authorization "${AUTH_HEADER}";
        proxy_set_header Content-Type \$http_content_type;
        proxy_set_header Content-Length \$http_content_length;
        proxy_set_header Connection "close";

        proxy_pass_header WWW-Authenticate;
        proxy_redirect http://${shtyl_IP}:${shtyl_PORT}/ \$http_x_ingress_path/;
        proxy_redirect http://${shtyl_IP}/ \$http_x_ingress_path/;
        proxy_redirect / \$http_x_ingress_path/;

        sub_filter_once off;
        sub_filter_types text/html text/css application/javascript text/javascript;
        sub_filter 'href="/' 'href="\$http_x_ingress_path/';
        sub_filter 'src="/' 'src="\$http_x_ingress_path/';
        sub_filter 'action="/' 'action="\$http_x_ingress_path/';
    }
}
EOF

echo "Запуск прокси Shtyl WEB Manager для ${shtyl_IP}:${shtyl_PORT}..."
exec nginx -g "daemon off;"
