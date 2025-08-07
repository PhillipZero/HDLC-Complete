To run the Echo example open two terminal windows. In the first window
start the Echo Server, in the second run the Echo Client.

Terminal 1:
  > python3 ./echo_server.py

Terminal 2:
  > python3 ./echo_client.py

At the prompt in the Echo Client window, type "i" and then the message. Ex:
  > i
  i frame data: real cool!
  2025-07-14 16:52:32,092|INFO	unittest:	echo response: "real cool!"

= Theory of Operation =

The Echo Server and Client may be configured to operate in three different
modes, Balanced Asyncronous Class (BAC), Unbalanced Asynchronous Class (UAC) and
 Normal Response Mode (NRM)

The echo server is configured as a Secondary station. It responds to
incoming connection requests and echos incoming data.

The echo client sends the data link setup command to begin communicating with
the server. While connected it writes data to the server. The UNC and UAC
version must send a RR,P frame to the server to solicit the server response.

When the program is complete it sends a disconnect data link command.

