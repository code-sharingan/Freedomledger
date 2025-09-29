const express = require('express');
const cors = require('cors');
const { AzureOpenAI } = require('openai');
const axios = require('axios');
const path = require('path');
require('dotenv').config({ path: path.join(__dirname, '.env.local') });

const app = express();
const PORT = process.env.PORT || 3001;

// Middleware
app.use(cors());
app.use(express.json());

// Azure OpenAI Configuration
const client = new AzureOpenAI({
  apiKey: process.env.AZURE_OPENAI_API_KEY,
  apiVersion: "2024-02-15-preview",
  endpoint: process.env.AZURE_OPENAI_ENDPOINT
});

// Your local MCP server URL
const MCP_SERVER_URL = "http://localhost:8001";

// Function definitions for Azure OpenAI
const FUNCTIONS = [
  {
    name: "get_transaction_data",
    description: "Get recent financial transactions and spending data",
    parameters: {
      type: "object",
      properties: {},
      required: []
    }
  },
  {
    name: "get_stock_quote",
    description: "Get current stock price and trading info",
    parameters: {
      type: "object",
      properties: {
        symbol: {
          type: "string",
          description: "Stock ticker symbol (e.g., AAPL, MSFT)"
        }
      },
      required: ["symbol"]
    }
  },
  {
    name: "get_stock_history",
    description: "Get historical stock price data",
    parameters: {
      type: "object",
      properties: {
        symbol: {
          type: "string",
          description: "Stock ticker symbol"
        },
        period: {
          type: "string",
          description: "Time period (1d, 5d, 1mo, 3mo, 6mo, 1y)",
          default: "1mo"
        }
      },
      required: ["symbol"]
    }
  },
  {
    name: "search_stocks",
    description: "Search for stocks by company name or symbol",
    parameters: {
      type: "object",
      properties: {
        query: {
          type: "string",
          description: "Company name or ticker to search for"
        }
      },
      required: ["query"]
    }
  }
];

// Function to call MCP server
async function callMCPFunction(functionName, parameters, userToken = null) {
  try {
    let response;
    const headers = userToken ? { 'X-User-Token': userToken } : {};
    
    if (functionName === "get_transaction_data") {
      // Pass the user token to MCP server
      response = await axios.get(`${MCP_SERVER_URL}/transactions`, {
        headers });
    } else if (functionName === "get_stock_quote") {
      response = await axios.post(`${MCP_SERVER_URL}/stock/quote`, {
        symbol: parameters.symbol
      }, {headers});
    } else if (functionName === "get_stock_history") {
      response = await axios.post(`${MCP_SERVER_URL}/stock/history`, {
        symbol: parameters.symbol,
        period: parameters.period || "1mo"
      }, {headers});
    } else if (functionName === "search_stocks") {
      response = await axios.post(`${MCP_SERVER_URL}/stock/search`, {
        query: parameters.query
      }, {headers});
    } else {
      return { error: `Unknown function: ${functionName}` };
    }
    
    return response.data.data;
  } catch (error) {
    console.error(`Error calling MCP function ${functionName}:`, error.message);
    return { error: `Failed to call ${functionName}: ${error.message}` };
  }
}

// Chat endpoint
app.post('/api/chat', async (req, res) => {
  try {
    const { message, userId } = req.body;

    // Extract the token from Authorization header
    const authHeader = req.headers.authorization;
    const userToken = authHeader && authHeader.startsWith('Bearer ') 
      ? authHeader.substring(7) 
      : null;
    
    console.log('User token received:', userToken ? 'Present' : 'Missing');
    
    if (!message) {
      return res.status(400).json({ error: 'Message is required' });
    }

    console.log(`Chat request from user ${userId}: ${message}`);

    // Create conversation with system prompt
    const messages = [
      {
        role: "system",
        content: "You are a helpful financial assistant. You can help users with their financial data, stock prices, and financial questions. Use the available functions to access their financial information when needed. Be friendly, professional, and provide clear, actionable advice."
      },
      {
        role: "user",
        content: message
      }
    ];

    // Call Azure OpenAI
    const response = await client.chat.completions.create({
      model: process.env.AZURE_OPENAI_MODEL || "gpt-4", // Add model to env vars
      messages: messages,
      functions: FUNCTIONS,
      function_call: "auto"
    });

    const aiMessage = response.choices[0].message;

    // Check if function call is needed
    if (aiMessage.function_call) {
      const functionName = aiMessage.function_call.name;
      const functionArgs = JSON.parse(aiMessage.function_call.arguments);
      
      console.log(`Calling function: ${functionName} with args:`, functionArgs);
      
      // Call MCP function
      const functionResult = await callMCPFunction(functionName, functionArgs, userToken);
      
      // Create new conversation with function result
      const messagesWithFunction = [
        ...messages,
        {
          role: "assistant",
          content: null,
          function_call: {
            name: functionName,
            arguments: JSON.stringify(functionArgs)
          }
        },
        {
          role: "function",
          name: functionName,
          content: JSON.stringify(functionResult)
        }
      ];

      // Get final response
      const finalResponse = await client.chat.completions.create({
        model: process.env.AZURE_OPENAI_MODEL || "gpt-4", // Use env var here too
        messages: messagesWithFunction
      });

      return res.json({ 
        response: finalResponse.choices[0].message.content,
        functionCalled: functionName
      });
    } else {
      // Direct response without function call
      return res.json({ 
        response: aiMessage.content 
      });
    }

  } catch (error) {
    console.error('Error in chat endpoint:', error);
    res.status(500).json({ 
      error: 'Failed to process chat message',
      details: error.message 
    });
  }
});

// Health check endpoint
app.get('/api/health', (req, res) => {
  res.json({ status: 'Server is running', mcpServer: MCP_SERVER_URL });
});

app.listen(PORT, () => {
  console.log(`🚀 AI Agent server running on port ${PORT}`);
  console.log(`📡 MCP Server URL: ${MCP_SERVER_URL}`);
  console.log(`🔗 Health check: http://localhost:${PORT}/api/health`);
});