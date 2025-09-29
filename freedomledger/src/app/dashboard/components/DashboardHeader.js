import React from 'react';

const DashboardHeader = ({ userData, financialHealthScore, getHealthScoreColor }) => {
  return (
    <div className="mb-8">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-3xl font-bold text-gray-900">
            Welcome back, {userData?.firstname || 'User'}!
          </h1>
          <p className="text-gray-700 mt-2">Track your budget, goals, and spending in one place</p>
        </div>

        {/* Financial Health Score */}
        <div className={`p-4 rounded-lg ${getHealthScoreColor(financialHealthScore)}`}>
          <div className="text-center">
            <p className="text-sm font-medium opacity-80">Financial Health</p>
            <p className="text-2xl font-bold">{financialHealthScore}%</p>
            <p className="text-xs opacity-70">
              {financialHealthScore >= 80 ? 'Excellent' :
                financialHealthScore >= 60 ? 'Good' :
                  financialHealthScore >= 40 ? 'Fair' : 'Needs Work'}
            </p>
          </div>
        </div>
      </div>
    </div>
  );
};

export default DashboardHeader;