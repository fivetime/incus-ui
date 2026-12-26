// The login of https.inc. Cockpit on the same machine checks the password, so
// there is none to set here; only root gets in, as the socket of Incus is his.
import fs from 'fs';

const PAGE = fs.readFileSync('/usr/share/incus-ui/login/index.html', 'utf8');
const COOKIE = '__Host-incus-ui';
const SESSIONS = () => ngx.shared.sessions;

function page(r, status, message) {
    r.headersOut['Content-Type'] = 'text/html; charset=utf-8';
    r.headersOut['Cache-Control'] = 'no-store';
    r.headersOut['Content-Security-Policy'] = "default-src 'none'; style-src 'unsafe-inline'; " +
        "form-action 'self'; frame-ancestors 'none'; base-uri 'none'";
    r.return(status, PAGE.replace('<!--message-->', message));
}

function setCookie(r, value, age) {
    r.headersOut['Set-Cookie'] = [`${COOKIE}=${value}; Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age=${age}`];
}

function session(r) {
    const found = (r.headersIn.Cookie || '').match(/(?:^|;\s*)__Host-incus-ui=([0-9a-f]{64})(?:;|$)/);
    return found && SESSIONS().has(found[1]) ? found[1] : null;
}

function check(r) {
    r.return(session(r) ? 204 : 401);
}

function form(r) {
    page(r, 200, '');
}

function field(body, name) {
    const pair = body.split('&').find((p) => p.startsWith(name + '='));
    return pair ? decodeURIComponent(pair.slice(name.length + 1).replace(/\+/g, ' ')) : '';
}

async function attempt(r) {
    if (r.method !== 'POST') {
        r.return(405);
        return;
    }
    // Another site must not log its visitor in, or have passwords tried.
    if (r.variables.foreign_site !== '0' || r.variables.foreign_origin !== '0') {
        r.return(403);
        return;
    }

    let user, password;
    try {
        const body = r.requestText || '';
        user = field(body, 'user');
        password = field(body, 'password');
    } catch (e) {
        r.return(400);
        return;
    }
    if (user !== 'root' || !password) {
        page(r, 401, 'Wrong user name or password. Only root can log in.');
        return;
    }

    let status = 0, answer = {};
    try {
        const reply = await ngx.fetch(r.variables.cockpit + '/cockpit/login', {
            headers: { Authorization: 'Basic ' + Buffer.from(`root:${password}`).toString('base64') },
        });
        status = reply.status;
        if (status === 200) {
            answer = await reply.json();
        }
    } catch (e) {
        r.error(`Cockpit did not answer: ${e.message}`);
        status = 0;
    }

    // Not any 200: the answer of a login has this token.
    if (status === 200 && answer && answer['csrf-token']) {
        const id = Buffer.from(crypto.getRandomValues(new Uint8Array(32))).toString('hex');
        SESSIONS().set(id, '1');
        setCookie(r, id, 12 * 3600);
        r.warn(`root logged in from ${r.remoteAddress}`);
        r.headersOut.Location = '/ui/';
        r.return(303);
    } else if (status === 401 || status === 403) {
        r.warn(`failed login from ${r.remoteAddress}`);
        page(r, 401, 'Wrong user name or password. Only root can log in.');
    } else {
        page(r, 502, 'Cockpit, which checks the password, does not answer.');
    }
}

function logout(r) {
    const id = session(r);
    if (id) {
        SESSIONS().delete(id);
    }
    setCookie(r, '', 0);
    r.headersOut.Location = '/login';
    r.return(303);
}

export default { check, form, attempt, logout };
