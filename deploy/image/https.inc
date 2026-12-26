# For a server that the network can reach:
#
#   server {
#       listen [2001:db8::1]:8444 ssl;
#       ssl_certificate     /etc/incus-ui/certs/server.cert;
#       ssl_certificate_key /etc/incus-ui/certs/server.key;
#       set $cockpit https://127.0.0.1:9090;
#       include /etc/nginx/https.inc;
#   }
#
# Every request but those of the login page needs a session.

root /usr/share/incus-ui;
ssl_protocols TLSv1.2 TLSv1.3;
ssl_session_tickets off;
# http:// on this port.
error_page 497 =301 https://$http_host$request_uri;

add_header X-Frame-Options DENY always;
add_header X-Content-Type-Options nosniff always;
# Not no-referrer: a browser would send its forms with "Origin: null".
add_header Referrer-Policy same-origin always;

location = /auth {
    internal;
    # That of the request it is asked about, which it does not read.
    client_max_body_size 0;
    js_content login.check;
}

location = /login {
    js_content login.form;
}

location = /login/try {
    # Every try costs Cockpit a process.
    limit_req zone=login burst=5 nodelay;
    client_max_body_size 4k;
    client_body_buffer_size 4k;
    js_content login.attempt;
}

# The second is what the UI calls when it finds itself logged out.
location ~ ^/(logout|oidc/logout)$ {
    js_content login.logout;
}

location = / {
    return 302 /ui/;
}

location = /ui {
    return 302 /ui/;
}

location /ui/ {
    auth_request /auth;
    error_page 401 = @login;
    expires -1;
    try_files $uri /ui/index.html;
}

location /ui/assets/ {
    auth_request /auth;
    expires 1h;
    try_files $uri =404;
}

location @login {
    return 302 /login;
}

location ~ ^/(1\.0|os|documentation)(/|$) {
    if ($foreign_site) {
        return 403;
    }
    if ($foreign_origin) {
        return 403;
    }
    auth_request /auth;
    include /etc/nginx/api.inc;
}

location / {
    return 404;
}
