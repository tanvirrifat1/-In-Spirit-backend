# WebSocket Chat API Documentation

## Overview
The chat system uses WebSocket connections for real-time messaging between participants in chat rooms. Authentication is handled via JWT tokens passed as query parameters.

## WebSocket Connection

### Base URL
```
ws://your-domain/ws/users/chat/{room_id}/
```

### Authentication
JWT token must be passed as a query parameter:
```
ws://your-domain/ws/users/chat/{room_id}/?token=your_jwt_token
```

### Connection Flow
1. Client initiates WebSocket connection with JWT token
2. Server validates JWT token and user authentication
3. Server checks if user is a participant in the chat room
4. If all checks pass, connection is accepted and user joins the room group
5. If any check fails, connection is immediately closed

### Connection Requirements
- Valid JWT authentication token
- User must be a participant in the specified chat room
- Chat room must exist

## Message Payloads

### Sending Messages (Client → Server)

#### Message Format
```json
{
    "message": "Hello, this is my message content"
}
```

#### Required Fields
- `message`: String content of the message (will be trimmed of whitespace)

#### Example
```json
{
    "message": "Hey everyone! How's it going?"
}
```

### Receiving Messages (Server → Client)

#### Message Format
```json
{
    "message": "Hello, this is my message content",
    "sender": "username",
    "timestamp": "2024-01-15T10:30:45.123456Z"
}
```

#### Response Fields
- `message`: The actual message content
- `sender`: Username of the message sender
- `timestamp`: ISO format timestamp when message was sent

#### Example
```json
{
    "message": "Hey everyone! How's it going?",
    "sender": "john_doe",
    "timestamp": "2024-01-15T10:30:45.123456Z"
}
```

## Connection Examples

### JavaScript/Browser Implementation
```javascript
// Assuming you have a JWT token stored
const token = localStorage.getItem('jwt_token');
const roomId = 123; // Chat room ID
const wsUrl = `ws://localhost:8000/ws/users/chat/${roomId}/?token=${token}`;

const chatSocket = new WebSocket(wsUrl);

// Connection opened
chatSocket.onopen = function(e) {
    console.log('Connected to chat room');
};

// Receive message
chatSocket.onmessage = function(e) {
    const data = JSON.parse(e.data);
    console.log('Message received:', data);
    
    // Display message in chat UI
    displayMessage(data.message, data.sender, data.timestamp);
};

// Send message
function sendMessage(messageText) {
    chatSocket.send(JSON.stringify({
        'message': messageText
    }));
}

// Connection closed
chatSocket.onclose = function(e) {
    console.log('Chat socket closed');
};

// Connection error
chatSocket.onerror = function(e) {
    console.error('Chat socket error:', e);
};
```

### React Hook Example
```javascript
import { useState, useEffect, useRef } from 'react';

function useChatSocket(roomId, token) {
    const [messages, setMessages] = useState([]);
    const [isConnected, setIsConnected] = useState(false);
    const socketRef = useRef(null);

    useEffect(() => {
        if (!token || !roomId) return;

        const wsUrl = `ws://localhost:8000/ws/users/chat/${roomId}/?token=${token}`;
        socketRef.current = new WebSocket(wsUrl);

        socketRef.current.onopen = () => {
            setIsConnected(true);
        };

        socketRef.current.onmessage = (event) => {
            const data = JSON.parse(event.data);
            setMessages(prev => [...prev, data]);
        };

        socketRef.current.onclose = () => {
            setIsConnected(false);
        };

        return () => {
            socketRef.current?.close();
        };
    }, [roomId, token]);

    const sendMessage = (message) => {
        if (socketRef.current?.readyState === WebSocket.OPEN) {
            socketRef.current.send(JSON.stringify({ message }));
        }
    };

    return { messages, isConnected, sendMessage };
}
```

### Python Client Example
```python
import asyncio
import websockets
import json

async def chat_client(room_id, token):
    uri = f"ws://localhost:8000/ws/users/chat/{room_id}/?token={token}"
    
    async with websockets.connect(uri) as websocket:
        print("Connected to chat room")
        
        # Listen for messages
        async def listen():
            async for message in websocket:
                data = json.loads(message)
                print(f"[{data['timestamp']}] {data['sender']}: {data['message']}")
        
        # Send a message
        await websocket.send(json.dumps({
            "message": "Hello from Python client!"
        }))
        
        # Keep listening
        await listen()

# Usage
# asyncio.run(chat_client(123, "your_jwt_token"))
```

## Error Handling

### Connection Errors
- **Invalid Token**: Connection will be closed immediately if JWT token is invalid or expired
- **Unauthorized**: Connection will be closed if user is not authenticated
- **Not a Participant**: Connection will be closed if user is not a participant in the chat room
- **Room Not Found**: Connection will be closed if chat room doesn't exist

### Message Errors
- Empty messages (after trimming whitespace) will still be processed but may appear as empty
- Invalid JSON format will cause the WebSocket to ignore the message

## Security Considerations

1. **JWT Token Expiration**: Ensure tokens are refreshed before expiration
2. **Room Participation**: Users can only connect to rooms they are participants in
3. **Message Persistence**: All messages are saved to the database
4. **Connection Validation**: Each connection validates user permissions

## Integration with REST API

### Getting Chat Rooms
```http
GET /api/chat/rooms/
Authorization: Bearer your_jwt_token
```

### Joining a Chat Room
```http
POST /api/chat/rooms/{room_id}/participants/
Authorization: Bearer your_jwt_token
```

### Getting Message History
```http
GET /api/chat/rooms/{room_id}/messages/
Authorization: Bearer your_jwt_token
```

## Development vs Production

### Development
```javascript
const wsUrl = `ws://localhost:8000/ws/users/chat/${roomId}/?token=${token}`;
```

### Production
```javascript
const wsUrl = `wss://your-domain.com/ws/users/chat/${roomId}/?token=${token}`;
```

Note: Use `wss://` (secure WebSocket) in production environments.

## Troubleshooting

### Common Issues
1. **Connection Refused**: Check if the Django Channels server is running
2. **Authentication Failed**: Verify JWT token is valid and not expired
3. **Access Denied**: Ensure user is a participant in the chat room
4. **Messages Not Appearing**: Check browser console for WebSocket errors

### Testing Connection
```javascript
// Test connection without sending messages
const testConnection = (roomId, token) => {
    const ws = new WebSocket(`ws://localhost:8000/ws/users/chat/${roomId}/?token=${token}`);
    
    ws.onopen = () => console.log('✅ Connection successful');
    ws.onclose = (e) => console.log('❌ Connection closed:', e.code);
    ws.onerror = (e) => console.log('🚨 Connection error:', e);
    
    setTimeout(() => ws.close(), 5000); // Close after 5 seconds
};
```
