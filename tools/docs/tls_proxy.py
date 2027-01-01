"""A local HTTPS front for the guide test server: https://localhost:8443 -> 127.0.0.1:8099.

    python tools/docs/tls_proxy.py --cert cert.pem --key key.pem

For the Inference Engine screenshots only: on a plain http server the module asks for an
extra confirmation and shows an "unencrypted" warning, which users of the real (https)
server never see. Make a throwaway self-signed certificate for ``localhost``
(``openssl req -x509 -newkey rsa:2048 -nodes -subj /CN=localhost
-addext subjectAltName=DNS:localhost -keyout key.pem -out cert.pem``) and add it to
the Slicer under test's ``share/Slicer-*/Slicer.crt``. Stdlib only; bytes are copied
both ways unchanged.
"""

import argparse
import socket
import ssl
import threading


def pipe(src, dst):
    try:
        while True:
            data = src.recv(65536)
            if not data:
                break
            dst.sendall(data)
    except OSError:
        pass
    finally:
        for s in (src, dst):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def serve(client, upstream):
    try:
        back = socket.create_connection(upstream)
    except OSError:
        client.close()
        return
    threading.Thread(target=pipe, args=(client, back), daemon=True).start()
    threading.Thread(target=pipe, args=(back, client), daemon=True).start()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--cert", required=True)
    ap.add_argument("--key", required=True)
    ap.add_argument("--port", type=int, default=8443)
    ap.add_argument("--upstream-port", type=int, default=8099)
    args = ap.parse_args(argv)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(args.cert, args.key)
    listener = socket.create_server(("127.0.0.1", args.port))
    print(f"https://localhost:{args.port} -> 127.0.0.1:{args.upstream_port}", flush=True)
    while True:
        raw, _ = listener.accept()
        try:
            conn = context.wrap_socket(raw, server_side=True)
        except (ssl.SSLError, OSError):
            raw.close()
            continue
        serve(conn, ("127.0.0.1", args.upstream_port))


if __name__ == "__main__":
    main()
