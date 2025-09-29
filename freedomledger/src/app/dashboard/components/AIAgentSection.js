import React from 'react';
import { Bot, Clock, Sparkles } from 'lucide-react';

const AIAgentSection = ({ userId }) => {
  return (
    <div className="p-6 max-w-7xl mx-auto h-full flex flex-col">
      <div className="bg-white rounded-lg shadow-sm border border-gray-200 flex flex-col h-full">
        {/* Header */}
        <div className="flex items-center p-6 border-b border-gray-200">
          <Bot className="h-8 w-8 text-blue-600 mr-3" />
          <div>
            <h1 className="text-2xl font-bold text-gray-900">AI Financial Assistant</h1>
            <p className="text-gray-600">Intelligent financial insights and personalized advice</p>
          </div>
        </div>

        {/* Coming Soon Content */}
        <div className="flex-1 flex items-center justify-center p-12">
          <div className="text-center max-w-md">
            <div className="flex justify-center mb-6">
              <div className="relative">
                <Bot className="h-24 w-24 text-blue-200" />
                <div className="absolute -top-2 -right-2">
                  <Sparkles className="h-8 w-8 text-yellow-500 animate-pulse" />
                </div>
              </div>
            </div>

            <h2 className="text-2xl font-bold text-gray-900 mb-4">AI Assistant Coming Soon</h2>

            <p className="text-gray-600 mb-6">
              We're developing an intelligent AI assistant that will help you with:
            </p>

            <div className="text-left space-y-3 mb-8">
              <div className="flex items-center space-x-3">
                <div className="w-2 h-2 bg-blue-500 rounded-full"></div>
                <span className="text-gray-700">Real-time spending analysis</span>
              </div>
              <div className="flex items-center space-x-3">
                <div className="w-2 h-2 bg-blue-500 rounded-full"></div>
                <span className="text-gray-700">Personalized budget recommendations</span>
              </div>
              <div className="flex items-center space-x-3">
                <div className="w-2 h-2 bg-blue-500 rounded-full"></div>
                <span className="text-gray-700">Financial goal optimization</span>
              </div>
              <div className="flex items-center space-x-3">
                <div className="w-2 h-2 bg-blue-500 rounded-full"></div>
                <span className="text-gray-700">Transaction categorization</span>
              </div>
              <div className="flex items-center space-x-3">
                <div className="w-2 h-2 bg-blue-500 rounded-full"></div>
                <span className="text-gray-700">Market insights and alerts</span>
              </div>
            </div>

            <div className="bg-blue-50 border border-blue-200 rounded-lg p-4">
              <div className="flex items-center justify-center space-x-2 text-blue-800">
                <Clock className="h-5 w-5" />
                <span className="font-medium">Feature in Development</span>
              </div>
              <p className="text-blue-700 text-sm mt-2">
                Our AI assistant is currently being trained on financial data and will be available in the next major update.
              </p>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};

export default AIAgentSection;