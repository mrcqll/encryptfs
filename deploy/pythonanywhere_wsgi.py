"""WSGI entry point for the PythonAnywhere-managed web server."""

from ipaddress import ip_address

from config.wsgi import application as django_application


def application(environ, start_response):
    # PythonAnywhere's load balancer sets X-Real-IP to the address it received.
    # Import this wrapper only on PythonAnywhere, behind that load balancer.
    client_ip = environ.get("HTTP_X_REAL_IP", "")
    try:
        environ["REMOTE_ADDR"] = str(ip_address(client_ip))
    except ValueError:
        pass
    return django_application(environ, start_response)
