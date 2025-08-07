To run the Streaming example open two terminal windows. In the first window
start the Streaming Server, in the second run the Streaming Client.

Terminal 1:
  > python3 ./streaming_server.py

Terminal 2:
  > python3 ./streaming_client.py

The streaming_client.py can send control messages to the server to instruct the
server to stream either alphabetic or numberic messages.
  ...
  2025-07-14 16:52:32,092|INFO	unittest:	received: "message C"
  > t
  toggle server output
  2025-07-14 16:52:33,092|INFO	unittest:	received: "message 4"

= Theory of Operation =

The Streaming Server and Client may be configured to operate in two different
modes, Balanced Connectionless Class (BCC) or Unbalanced Asynchronous
Class (UAC)

Option 20