To run the Streaming example open two terminal windows. In the first window
start the Streaming Server, in the second run the Streaming Client.

Terminal 1:
  > python3 ./streaming_server.py

Terminal 2:
  > python3 ./streaming_client.py

= Theory of Operation =

The Streaming Server and Client may be configured to operate in two different
modes, Balanced Connectionless Class (BCC) or Unbalanced Connectionless
Class (UCC)

The streaming server is configured as a UCC Tributary or BCC Peer station. The
server begins sending messages upon startup and sends a new message every
second. Messages not received by the client are lost. Corrupted messages are
discarded and there are no retransmissions.

The client receives messages and displays the message in the terminal window.
