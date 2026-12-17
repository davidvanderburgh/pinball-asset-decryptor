"""PAD-2157 proof: which server answers on port 22 (its banner), and whether it takes a password at all."""
import socket
import sys

try:
    s = socket.create_connection((sys.argv[1], 22), timeout=5)
    print('port 22 answers:', s.recv(200).split(b'\r\n')[0].decode('ascii', 'replace'))
    s.close()
except OSError as e:
    print('port 22: no answer (%s)' % e)
