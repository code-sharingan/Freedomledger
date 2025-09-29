// dataTransform.ts - Shared data transformation utilities for budget visualizations

export interface FinalCategoryData {
  name: string;
  limit: number;
  spent: number;
  remaining: number;
  percentage: number;
  mappedCategory: string;
  hasDetailedCategories?: boolean;
  detailedBreakdown?: DetailedCategoryData[];
}

export interface DetailedCategoryData {
  name: string;
  limit: number;
  spent: number;
  remaining: number;
  percentage: number;
  mappedCategory: string;
}

export function computeFinalCategoryData(
  budgetData: any,
  transactionData: any[],
  categoryOverrides: Record<string, any> = {}
): FinalCategoryData[] {
  // Basic data validation
  if (!budgetData?.data?.[0]?.budget || !transactionData || !Array.isArray(transactionData)) {
    console.error('computeFinalCategoryData: Invalid or missing data');
    return [];
  }

  const budget = budgetData.data[0].budget;

  // Filter transactions to current month only for budget visualizations
  const now = new Date();
  const currentMonth = now.getMonth();
  const currentYear = now.getFullYear();

  const currentMonthTransactions = transactionData.filter(transaction => {
    const transactionDate = new Date(transaction.date || new Date());
    return transactionDate.getMonth() === currentMonth &&
           transactionDate.getFullYear() === currentYear;
  });

  const transactions = currentMonthTransactions;

  // Calculate spending by main category with special handling for cross-category items and overrides
  const categorySpending: Record<string, number> = {};
  transactions.forEach(transaction => {
    const transactionId = transaction.transaction_id || `${transaction.date}-${transaction.amount}`;
    const override = categoryOverrides[transactionId];

    // Skip transfer transactions to avoid double-counting (backup filter)
    const pfc = transaction.personal_finance_category;
    const primaryCategory = pfc?.primary;
    const detailedCategory = pfc?.detailed;

    const isTransfer = (
      primaryCategory === 'TRANSFER_OUT' ||
      detailedCategory === 'LOAN_PAYMENTS_CREDIT_CARD_PAYMENT'
    );

    if (isTransfer) {
      console.debug(`Filtering out transfer transaction: ${transaction.merchant_name || 'Unknown'} (${primaryCategory}/${detailedCategory})`);
      return; // Skip this transaction
    }

    let mainCategory: string | undefined;

    // Check for category override first
    if (override) {
      mainCategory = override.mappedCategory;
    } else {
      // Use original category
      mainCategory = transaction.personal_finance_category?.primary;
      const detailedCategory = transaction.personal_finance_category?.detailed;

      if (mainCategory) {
        // Special handling for streaming services - they should contribute to Entertainment total
        if (mainCategory === 'ENTERTAINMENT' && detailedCategory && detailedCategory.includes('STREAMING')) {
          // Already using mainCategory, this is just for clarity
        }
      }
    }

    if (mainCategory) {
      categorySpending[mainCategory] = (categorySpending[mainCategory] || 0) + Math.abs(transaction.amount);
    } else {
      // Fallback to category array if no personal_finance_category and no override
      const fallbackCategory = transaction.category?.[0];
      if (fallbackCategory) {
        const formattedCategory = fallbackCategory.toUpperCase().replace(/\s+/g, '_');
        categorySpending[formattedCategory] = (categorySpending[formattedCategory] || 0) + Math.abs(transaction.amount);
      }
    }
  });

  // Map budget categories to spending data
  const budgetCategories = [
    ...(budget.fixed_costs || []),
    ...(budget.variable_expenses || [])
  ];

  const categoryMap: Record<string, string> = {
    "Food and Drink": "FOOD_AND_DRINK",
    "Entertainment": "ENTERTAINMENT",
    "Travel": "TRANSPORTATION",
    "Transportation": "TRANSPORTATION",
    "Shops": "GENERAL_MERCHANDISE",
    "Shopping": "GENERAL_MERCHANDISE",
    "Rent": "RENT_AND_UTILITIES",
    "Utilities": "RENT_AND_UTILITIES",
    "Rent and Utilities": "RENT_AND_UTILITIES",
    "Internet": "RENT_AND_UTILITIES",
    "Electric": "RENT_AND_UTILITIES",
    "Healthcare": "MEDICAL",
    "Insurance": "LOAN_PAYMENTS",
    "Streaming Services": "ENTERTAINMENT" // Handle streaming services
  };

  const chartData = budgetCategories.map(category => {
    let mappedCategory = categoryMap[category.name];
    let spent = 0;
    
    if (!mappedCategory) {
      const lowerName = category.name.toLowerCase();
      if (lowerName.includes('rent') || lowerName.includes('utilities')) mappedCategory = 'RENT_AND_UTILITIES';
      else if (lowerName.includes('food') || lowerName.includes('dining')) mappedCategory = 'FOOD_AND_DRINK';
      else if (lowerName.includes('transport') || lowerName.includes('gas')) mappedCategory = 'TRANSPORTATION';
      else if (lowerName.includes('shop')) mappedCategory = 'GENERAL_MERCHANDISE';
      else if (lowerName.includes('streaming')) mappedCategory = 'ENTERTAINMENT'; // Handle variations
      else mappedCategory = category.name.toUpperCase().replace(/\s+/g, '_');
    }
    
    // Get spending for mapped category
    spent = categorySpending[mappedCategory] || 0;
    
    // If category name matches a primary category exactly, include all spending from that category
    if (category.name.toUpperCase().replace(/\s+/g, '_') === mappedCategory) {
      spent = categorySpending[mappedCategory] || 0;
    }
    
    const limit = parseFloat(category.limit) || 0;
    return {
      name: category.name,
      limit,
      spent,
      remaining: Math.max(0, limit - spent),
      percentage: limit > 0 ? (spent / limit) * 100 : 0,
      mappedCategory
    };
  });

  const validChartData = chartData.filter(item => item.limit > 0);

  if (validChartData.length === 0) {
    console.error('No valid chart data');
    return [];
  }

  // Combine data for categories that map to the same Plaid category
  const combinedData: Record<string, FinalCategoryData> = {};
  validChartData.forEach(item => {
    const key = item.mappedCategory;
    if (!combinedData[key]) {
      combinedData[key] = {
        name: item.mappedCategory === 'RENT_AND_UTILITIES' ? 'Rent and Utilities' :
              item.mappedCategory === 'FOOD_AND_DRINK' ? 'Food and Drink' :
              item.mappedCategory === 'GENERAL_MERCHANDISE' ? 'Shopping' :
              item.mappedCategory === 'TRANSPORTATION' ? 'Transportation' :
              item.name,
        limit: 0,
        spent: 0,
        remaining: 0,
        percentage: 0,
        mappedCategory: key
      };
    }
    combinedData[key].limit += item.limit;
    combinedData[key].spent += item.spent;
  });

  // Recalculate derived values for combined data
  const finalChartData: FinalCategoryData[] = Object.values(combinedData).map(item => ({
    ...item,
    remaining: Math.max(0, item.limit - item.spent),
    percentage: item.limit > 0 ? (item.spent / item.limit) * 100 : 0
  }));

  return finalChartData;
}

// Function to get detailed category breakdown for a specific main category
export function getDetailedCategoryBreakdown(
  budgetData: any,
  transactionData: any[],
  mainCategoryName: string,
  categoryOverrides: Record<string, any> = {}
): DetailedCategoryData[] {
  if (!budgetData?.data?.[0]?.budget || !transactionData || !Array.isArray(transactionData)) {
    return [];
  }

  const budget = budgetData.data[0].budget;

  // Filter transactions to current month only for detailed breakdown
  const now = new Date();
  const currentMonth = now.getMonth();
  const currentYear = now.getFullYear();

  const currentMonthTransactions = transactionData.filter(transaction => {
    const transactionDate = new Date(transaction.date || new Date());
    return transactionDate.getMonth() === currentMonth &&
           transactionDate.getFullYear() === currentYear;
  });

  const transactions = currentMonthTransactions;

  // Find the main category in the budget
  const allCategories = [
    ...(budget.fixed_costs || []),
    ...(budget.variable_expenses || [])
  ];

  const mainCategory = allCategories.find(cat => cat.name === mainCategoryName);
  if (!mainCategory || !mainCategory.detailed_categories || mainCategory.detailed_categories.length === 0) {
    return [];
  }

  // Calculate spending by detailed category
  const categorySpending: Record<string, number> = {};
  transactions.forEach(transaction => {
    // Skip transfer transactions (backup filter)
    const pfc = transaction.personal_finance_category;
    const primaryCategory = pfc?.primary;
    const detailedCategory = pfc?.detailed;

    const isTransfer = (
      primaryCategory === 'TRANSFER_OUT' ||
      detailedCategory === 'LOAN_PAYMENTS_CREDIT_CARD_PAYMENT'
    );

    if (isTransfer) {
      return; // Skip this transaction
    }

    if (detailedCategory) {
      categorySpending[detailedCategory] = (categorySpending[detailedCategory] || 0) + Math.abs(transaction.amount);
    }
  });

  // Map detailed categories to spending
  const detailedBreakdown: DetailedCategoryData[] = mainCategory.detailed_categories.map(detailedCat => {
    // Extract the detailed category ID from the full name (e.g., "Entertainment - Video Games" -> find matching ID)
    const categoryNameParts = detailedCat.name.split(' - ');
    const detailedName = categoryNameParts.length > 1 ? categoryNameParts[1] : detailedCat.name;
    
    // Try to match with transaction detailed categories
    let spent = 0;
    const detailedKeys = Object.keys(categorySpending);
    const matchingKey = detailedKeys.find(key => 
      key.toLowerCase().includes(detailedName.toLowerCase()) ||
      detailedName.toLowerCase().includes(key.toLowerCase())
    );
    
    if (matchingKey) {
      spent = categorySpending[matchingKey];
    }

    const limit = parseFloat(detailedCat.limit) || 0;
    return {
      name: detailedCat.name,
      limit,
      spent,
      remaining: Math.max(0, limit - spent),
      percentage: limit > 0 ? (spent / limit) * 100 : 0,
      mappedCategory: detailedCat.name
    };
  });

  return detailedBreakdown.filter(item => item.limit > 0);
}

// Enhanced function that includes detailed category information
export function computeFinalCategoryDataWithDetails(
  budgetData: any,
  transactionData: any[],
  categoryOverrides: Record<string, any> = {}
): FinalCategoryData[] {
  const baseData = computeFinalCategoryData(budgetData, transactionData, categoryOverrides);
  
  if (!budgetData?.data?.[0]?.budget) {
    return baseData;
  }

  const budget = budgetData.data[0].budget;
  const allCategories = [
    ...(budget.fixed_costs || []),
    ...(budget.variable_expenses || [])
  ];

  // Enhance the data with detailed category information
  return baseData.map(categoryData => {
    const originalCategory = allCategories.find(cat => cat.name === categoryData.name);
    if (originalCategory && originalCategory.detailed_categories && originalCategory.detailed_categories.length > 0) {
      const detailedBreakdown = getDetailedCategoryBreakdown(budgetData, transactionData, categoryData.name, categoryOverrides);
      return {
        ...categoryData,
        hasDetailedCategories: true,
        detailedBreakdown
      };
    }
    return {
      ...categoryData,
      hasDetailedCategories: false
    };
  });
}