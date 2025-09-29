import React, { useState, useEffect } from 'react';
import { Users, CreditCard, Building2, Settings, Plus, AlertCircle, Loader2, Eye, EyeOff } from 'lucide-react';
import AccountSelectionModal from '../modals/AccountSelectionModal';
import EnhancedGroupInviteModal from '../modals/EnhancedGroupInviteModal';
import apiClient from '../../../lib/apiClient';

const GroupDashboard = ({ groupId, groupName, className = '' }) => {
  const [sharedAccounts, setSharedAccounts] = useState([]);
  const [mySharedAccounts, setMySharedAccounts] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [showAccountModal, setShowAccountModal] = useState(false);
  const [showInviteModal, setShowInviteModal] = useState(false);
  const [showBalances, setShowBalances] = useState(false);

  useEffect(() => {
    if (groupId) {
      loadGroupSharedAccounts();
    }
  }, [groupId]);

  const loadGroupSharedAccounts = async () => {
    try {
      setLoading(true);
      setError('');
      const result = await apiClient.getGroupSharedAccounts(groupId);
      console.log('DEBUG: Received shared accounts data:', result);
      setSharedAccounts(result || []);
      
      // Filter to get current user's shared accounts
      // This would need user context to properly filter
      // For now, we'll show all accounts
    } catch (err) {
      console.error('Error loading group shared accounts:', err);
      setError('Failed to load shared accounts. Please try again.');
    } finally {
      setLoading(false);
    }
  };

  const handleUpdateMyAccounts = async (selectedAccounts) => {
    try {
      setError('');
      await apiClient.updateMySharedAccounts(groupId, selectedAccounts);
      setMySharedAccounts(selectedAccounts);
      await loadGroupSharedAccounts(); // Refresh the full list
    } catch (err) {
      console.error('Error updating shared accounts:', err);
      setError('Failed to update shared accounts. Please try again.');
    }
  };

  const formatAccountBalance = (balance) => {
    if (balance === null || balance === undefined) return 'N/A';
    return new Intl.NumberFormat('en-US', {
      style: 'currency',
      currency: 'USD'
    }).format(balance);
  };

  const getAccountTypeColor = (accountType) => {
    const type = accountType?.toLowerCase() || '';
    if (type.includes('checking')) return 'bg-blue-100 text-blue-800';
    if (type.includes('savings')) return 'bg-green-100 text-green-800';
    if (type.includes('credit')) return 'bg-purple-100 text-purple-800';
    if (type.includes('investment')) return 'bg-indigo-100 text-indigo-800';
    return 'bg-gray-100 text-gray-800';
  };

  const groupAccountsByUser = () => {
    const grouped = {};
    sharedAccounts.forEach(account => {
      const userId = account.added_by;
      if (!grouped[userId]) {
        grouped[userId] = {
          user_name: `User ${userId}`, // TODO: Get actual user name from backend
          accounts: []
        };
      }
      // Transform the account to match expected format
      const transformedAccount = {
        ...account.account_details,
        id: account.id,
        added_by: account.added_by,
        // Add missing fields that AccountCard expects
        balance: account.account_details.current_balance
      };
      grouped[userId].accounts.push(transformedAccount);
    });
    return grouped;
  };

  const AccountCard = ({ account }) => (
    <div className="border border-gray-200 rounded-lg p-4 hover:shadow-sm transition-shadow">
      <div className="flex items-center justify-between mb-3">
        <div className="flex items-center space-x-3">
          <div className="p-2 bg-blue-100 rounded-lg">
            <CreditCard className="h-5 w-5 text-blue-600" />
          </div>
          <div>
            <h4 className="font-medium text-gray-900">{account.account_name}</h4>
            <div className="flex items-center space-x-2 mt-1">
              <span className={`px-2 py-1 text-xs font-medium rounded-full ${getAccountTypeColor(account.account_type)}`}>
                {account.account_type}
              </span>
              {account.institution_name && (
                <span className="text-xs text-gray-500">{account.institution_name}</span>
              )}
            </div>
            {account.mask && (
              <div className="text-xs text-gray-500 mt-1">
                Account ending in •••• {account.mask}
              </div>
            )}
          </div>
        </div>
        
        {account.current_balance !== null && account.current_balance !== undefined && showBalances && (
          <div className="text-right">
            <div className="font-medium text-gray-900">
              {formatAccountBalance(account.current_balance)}
            </div>
          </div>
        )}
      </div>
      
      {account.mask && (
        <div className="text-sm text-gray-500">
          Account ending in {account.mask}
        </div>
      )}
    </div>
  );

  if (loading) {
    return (
      <div className={`bg-white rounded-lg shadow-sm border border-gray-200 ${className}`}>
        <div className="p-6">
          <div className="flex items-center justify-center py-8">
            <Loader2 className="h-8 w-8 animate-spin text-blue-600" />
            <span className="ml-2 text-gray-600">Loading group dashboard...</span>
          </div>
        </div>
      </div>
    );
  }

  return (
    <>
      <div className={`bg-white rounded-lg shadow-sm border border-gray-200 ${className}`}>
        {/* Header */}
        <div className="p-6 border-b border-gray-200">
          <div className="flex items-center justify-between">
            <div className="flex items-center space-x-3">
              <div className="p-2 bg-blue-100 rounded-lg">
                <Users className="h-6 w-6 text-blue-600" />
              </div>
              <div>
                <h2 className="text-lg font-semibold text-gray-900">{groupName}</h2>
                <p className="text-sm text-gray-600">Group Dashboard</p>
              </div>
            </div>
            
            <div className="flex items-center space-x-2">
              <button
                onClick={() => setShowBalances(!showBalances)}
                className="flex items-center px-3 py-1 text-sm text-gray-600 hover:text-gray-800 transition-colors"
                title={showBalances ? 'Hide balances' : 'Show balances'}
              >
                {showBalances ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
              </button>
              
              <button
                onClick={() => setShowAccountModal(true)}
                className="flex items-center px-3 py-1 text-sm text-blue-600 hover:text-blue-800 transition-colors"
              >
                <Settings className="h-4 w-4 mr-1" />
                Manage My Accounts
              </button>
              
              <button
                onClick={() => setShowInviteModal(true)}
                className="flex items-center px-3 py-2 bg-blue-600 text-white text-sm rounded-lg hover:bg-blue-700 transition-colors"
              >
                <Plus className="h-4 w-4 mr-1" />
                Invite Member
              </button>
            </div>
          </div>
        </div>

        {/* Content */}
        <div className="p-6">
          {error && (
            <div className="mb-6 bg-red-50 border border-red-200 rounded-lg p-3 flex items-center">
              <AlertCircle className="h-5 w-5 text-red-500 mr-2" />
              <p className="text-sm text-red-600">{error}</p>
            </div>
          )}

          {/* Stats */}
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4 mb-8">
            <div className="bg-blue-50 rounded-lg p-4">
              <div className="flex items-center">
                <div className="p-2 bg-blue-100 rounded-lg mr-3">
                  <CreditCard className="h-5 w-5 text-blue-600" />
                </div>
                <div>
                  <div className="text-2xl font-bold text-blue-900">{sharedAccounts.length}</div>
                  <div className="text-sm text-blue-600">Total Shared Accounts</div>
                </div>
              </div>
            </div>
            
            <div className="bg-green-50 rounded-lg p-4">
              <div className="flex items-center">
                <div className="p-2 bg-green-100 rounded-lg mr-3">
                  <Users className="h-5 w-5 text-green-600" />
                </div>
                <div>
                  <div className="text-2xl font-bold text-green-900">
                    {Object.keys(groupAccountsByUser()).length}
                  </div>
                  <div className="text-sm text-green-600">Contributing Members</div>
                </div>
              </div>
            </div>
            
            <div className="bg-purple-50 rounded-lg p-4">
              <div className="flex items-center">
                <div className="p-2 bg-purple-100 rounded-lg mr-3">
                  <Building2 className="h-5 w-5 text-purple-600" />
                </div>
                <div>
                  <div className="text-2xl font-bold text-purple-900">
                    {new Set(sharedAccounts.map(acc => acc.account_details?.institution_name).filter(Boolean)).size}
                  </div>
                  <div className="text-sm text-purple-600">Institutions</div>
                </div>
              </div>
            </div>
          </div>

          {/* Shared Accounts by User */}
          {Object.keys(groupAccountsByUser()).length === 0 ? (
            <div className="text-center py-12 text-gray-500">
              <CreditCard className="h-16 w-16 mx-auto mb-4 text-gray-300" />
              <h3 className="text-lg font-medium text-gray-900 mb-2">No Shared Accounts</h3>
              <p className="text-gray-600 mb-6">
                Group members haven't shared any accounts yet. Start by sharing some of your accounts or inviting others to join.
              </p>
              <div className="flex justify-center space-x-4">
                <button
                  onClick={() => setShowAccountModal(true)}
                  className="px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700 transition-colors"
                >
                  Share My Accounts
                </button>
                <button
                  onClick={() => setShowInviteModal(true)}
                  className="px-4 py-2 border border-gray-300 text-gray-700 rounded-lg hover:bg-gray-50 transition-colors"
                >
                  Invite Members
                </button>
              </div>
            </div>
          ) : (
            <div className="space-y-8">
              {Object.entries(groupAccountsByUser()).map(([userId, userData]) => (
                <div key={userId} className="space-y-4">
                  <div className="flex items-center space-x-2">
                    <h3 className="text-lg font-medium text-gray-900">{userData.user_name}</h3>
                    <span className="px-2 py-1 bg-gray-100 text-gray-600 text-xs rounded-full">
                      {userData.accounts.length} account{userData.accounts.length !== 1 ? 's' : ''}
                    </span>
                  </div>
                  
                  <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
                    {userData.accounts.map((account, index) => (
                      <AccountCard key={index} account={account} />
                    ))}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Modals */}
      <AccountSelectionModal
        isOpen={showAccountModal}
        onClose={() => setShowAccountModal(false)}
        onAccountsSelected={handleUpdateMyAccounts}
        preSelectedAccounts={mySharedAccounts}
        title="Manage Shared Accounts"
      />

      <EnhancedGroupInviteModal
        isOpen={showInviteModal}
        onClose={() => setShowInviteModal(false)}
      />
    </>
  );
};

export default GroupDashboard;