import os

server_path = r'I:\refactored_rover\pi4b\touchscreen\server.py'
with open(server_path, 'r', encoding='utf-8') as f:
    text = f.read()

text = text.replace('from fastapi import FastAPI, Request, Response', 'from fastapi import FastAPI, Request, Response\nfrom fastapi.responses import StreamingResponse')
text = text.replace('return Response(', 'return StreamingResponse(')

with open(server_path, 'w', encoding='utf-8') as f:
    f.write(text)

