# backend/generate_budget_template.py
import json
import asyncio
from typing import List, Dict, Optional, Tuple
from datetime import datetime
from frivolous import frivolous_classifier
import numpy as np

# Constants for budget calculation
EMERGENCY_FUND_PERCENTAGE = 0.05  # 5% for emergency/buffer
MIN_VARIABLE_EXPENSE_REDUCTION = 0.70  # Don't reduce variable expenses below 70% of current
MAX_VARIABLE_EXPENSE_REDUCTION = 1.0   # Don't increase above 100% of current

class BudgetTemplateGenerator:
    def __init__(self, spending_data: Dict):
        """Initialize with classified spending data"""
        self.spending_data = frivolous_classifier.classify(spending_data)
        self.user_financial_data = self._categorize_transactions(self.spending_data["added"])
        
    def _categorize_transactions(self, transactions: List[Dict]) -> Dict:
        """Categorize transactions into fixed costs and variable expenses"""
        fixed_costs_dict = {}
        variable_expenses_dict = {}
        frivolous_expenses = 0.0
        
        # Calculate date range for averaging
        dates = [datetime.strptime(t["date"], "%Y-%m-%d") for t in transactions if "date" in t]
        if not dates:
            return {
                "income": 4000.0,  # Default income
                "fixed_costs": [],
                "variable_expenses": [],
                "frivolous_total": 0.0,
                "months_span": 1
            }
        
        earliest_date = min(dates)
        latest_date = max(dates)
        months_span = max(1, (latest_date.year - earliest_date.year) * 12 + latest_date.month - earliest_date.month + 1)

        # Process transactions
        for transaction in transactions:
            if "personal_finance_category" not in transaction:
                continue
                
            primary_category = transaction["personal_finance_category"]["primary"]
            detailed_category = transaction["personal_finance_category"]["detailed"]
            amount = transaction["amount"]
            is_frivolous = transaction.get("frivolous", False)

            if is_frivolous:
                frivolous_expenses += amount

            # Fixed costs - utilities, rent, insurance, etc.
            if primary_category in ["RENT_AND_UTILITIES", "LOAN_PAYMENTS"]:
                category_key = self._get_category_key(detailed_category, primary_category)
                if category_key:
                    if category_key in fixed_costs_dict:
                        fixed_costs_dict[category_key] += amount
                    else:
                        fixed_costs_dict[category_key] = amount
                        
            # Streaming services as fixed costs
            elif primary_category == "ENTERTAINMENT" and "STREAMING" in detailed_category:
                category_key = "streaming_services"
                if category_key in fixed_costs_dict:
                    fixed_costs_dict[category_key] += amount
                else:
                    fixed_costs_dict[category_key] = amount
                    
            # Variable expenses
            else:
                category_key = self._get_variable_category_key(primary_category, detailed_category)
                if category_key:
                    if category_key in variable_expenses_dict:
                        variable_expenses_dict[category_key] += amount
                    else:
                        variable_expenses_dict[category_key] = amount

        # Average the costs over the months span
        fixed_costs = [
            {key: round(value / months_span, 2)} 
            for key, value in fixed_costs_dict.items()
        ]
        variable_expenses = [
            {key: round(value / months_span, 2)} 
            for key, value in variable_expenses_dict.items()
        ]

        # Calculate income (estimate based on spending + 20% buffer)
        total_spending = sum(fixed_costs_dict.values()) + sum(variable_expenses_dict.values())
        estimated_income = round((total_spending / months_span) * 1.2, 2)

        return {
            "income": max(estimated_income, 4000.0),  # Minimum income threshold
            "fixed_costs": fixed_costs,
            "variable_expenses": variable_expenses,
            "frivolous_total": round(frivolous_expenses / months_span, 2),
            "months_span": months_span
        }
    
    def _get_category_key(self, detailed: str, primary: str) -> Optional[str]:
        """Map detailed category to a readable key for fixed costs"""
        mapping = {
            "RENT": "rent",
            "MORTGAGE": "mortgage",
            "ELECTRIC": "electricity",
            "GAS": "gas_utilities",
            "WATER": "water",
            "INTERNET": "internet",
            "PHONE": "phone",
            "INSURANCE": "insurance",
            "LOAN": "loan_payments",
            "STREAMING": "streaming_services"
        }
        
        for key, value in mapping.items():
            if key in detailed.upper():
                return value
        
        # Fallback to primary category
        if primary == "LOAN_PAYMENTS":
            return "loan_payments"
        
        return None
    
    def _get_variable_category_key(self, primary: str, detailed: str) -> Optional[str]:
        """Map categories to readable keys for variable expenses"""
        # Primary category mappings
        primary_mapping = {
            "FOOD_AND_DRINK": "food_and_dining",
            "TRANSPORTATION": "transportation",
            "ENTERTAINMENT": "entertainment",
            "GENERAL_MERCHANDISE": "shopping",
            "PERSONAL_CARE": "personal_care",
            "MEDICAL": "healthcare",
            "TRAVEL": "travel"
        }
        
        # Detailed overrides
        if "GROCERIES" in detailed:
            return "groceries"
        elif "RESTAURANT" in detailed and "FAST_FOOD" not in detailed:
            return "restaurants"
        elif "FAST_FOOD" in detailed:
            return "fast_food"
        elif "COFFEE" in detailed:
            return "coffee_shops"
        elif "GAS" in detailed and primary == "TRANSPORTATION":
            return "gas"
        elif "CLOTHING" in detailed:
            return "clothing"
        
        return primary_mapping.get(primary, None)
    
    def _calculate_monthly_contribution(self, goal: Dict, duration_months: int) -> float:
        """Calculate required monthly contribution for a goal"""
        remaining_amount = goal["target_amount"] - goal["progress"]
        if remaining_amount <= 0:
            return 0.0
            
        # For debt goals with interest
        if "interest_rate" in goal and goal["interest_rate"] > 0:
            # Simple interest calculation for now
            # TODO: Implement compound interest calculation
            monthly_contribution = remaining_amount / duration_months
            interest_per_month = (remaining_amount * goal["interest_rate"] / 100) / 12
            monthly_contribution += interest_per_month
        else:
            monthly_contribution = remaining_amount / duration_months
            
        return round(monthly_contribution, 2)
    
    def _optimize_budget_allocation(
        self, 
        income: float, 
        fixed_costs: List[Dict], 
        variable_expenses: List[Dict], 
        monthly_goal_contribution: float,
        frivolous_total: float,
        timeline: str
    ) -> Tuple[List[Dict], List[Dict], float]:
        """Optimize budget allocation based on timeline and goals"""
        
        total_fixed = sum(list(cost.values())[0] for cost in fixed_costs)
        total_variable = sum(list(expense.values())[0] for expense in variable_expenses)
        
        # Calculate available income after fixed costs and emergency fund
        emergency_fund = income * EMERGENCY_FUND_PERCENTAGE
        available_for_variable_and_goals = income - total_fixed - emergency_fund
        
        # Adjust variable expenses based on timeline
        if timeline == "Short-term":
            # Aggressive savings - reduce variable expenses more
            reduction_factor = 0.7  # Reduce to 70% of current
        elif timeline == "Medium-term":
            # Moderate savings
            reduction_factor = 0.85  # Reduce to 85% of current
        else:  # Long-term
            # Relaxed savings
            reduction_factor = 0.95  # Reduce to 95% of current
        
        # Apply frivolous spending insights
        adjusted_variable_expenses = []
        for expense in variable_expenses:
            category = list(expense.keys())[0]
            current_amount = list(expense.values())[0]
            
            # Apply stronger reduction to categories with high frivolous spending
            if category in ["entertainment", "restaurants", "fast_food", "coffee_shops"]:
                # These categories typically have more frivolous spending
                adjusted_amount = current_amount * (reduction_factor * 0.9)
            else:
                adjusted_amount = current_amount * reduction_factor
            
            adjusted_amount = max(adjusted_amount, current_amount * MIN_VARIABLE_EXPENSE_REDUCTION)
            adjusted_amount = min(adjusted_amount, current_amount * MAX_VARIABLE_EXPENSE_REDUCTION)
            
            adjusted_variable_expenses.append({category: round(adjusted_amount, 2)})
        
        # Calculate remaining after optimization
        total_adjusted_variable = sum(list(expense.values())[0] for expense in adjusted_variable_expenses)
        remaining_unallocated = available_for_variable_and_goals - total_adjusted_variable - monthly_goal_contribution
        
        # If we're over budget, further reduce variable expenses proportionally
        if remaining_unallocated < 0:
            scale_factor = (available_for_variable_and_goals - monthly_goal_contribution) / total_adjusted_variable
            scale_factor = max(scale_factor, MIN_VARIABLE_EXPENSE_REDUCTION)
            
            adjusted_variable_expenses = [
                {list(expense.keys())[0]: round(list(expense.values())[0] * scale_factor, 2)}
                for expense in adjusted_variable_expenses
            ]
            
            remaining_unallocated = 0
        
        return fixed_costs, adjusted_variable_expenses, round(remaining_unallocated, 2)
    
    async def generate_budget_templates(self, goals: List[Dict]) -> List[Dict]:
        """Generate multiple budget templates for all goals"""
        if not goals:
            return []
        
        timelines = [
            {"timeline": "Short-term", "duration_months": 6},
            {"timeline": "Medium-term", "duration_months": 12},
            {"timeline": "Long-term", "duration_months": 24}
        ]
        
        budget_templates = []
        
        for goal in goals:
            for timeline_info in timelines:
                try:
                    template = await self.generate_single_budget_template(
                        goal=goal,
                        timeline=timeline_info["timeline"],
                        duration_months=timeline_info["duration_months"]
                    )
                    budget_templates.append(template)
                except Exception as e:
                    print(f"Error generating template for {goal['goal_name']}: {e}")
                    continue
        
        return budget_templates
    
    async def generate_single_budget_template(
        self, 
        goal: Dict, 
        timeline: str, 
        duration_months: int
    ) -> Dict:
        """Generate a single budget template for a specific goal and timeline"""
        
        # Calculate monthly contribution needed
        monthly_goal_contribution = self._calculate_monthly_contribution(goal, duration_months)
        
        # Get base financial data
        user_data = self.user_financial_data
        income = user_data["income"]
        fixed_costs = user_data["fixed_costs"].copy()
        variable_expenses = user_data["variable_expenses"].copy()
        frivolous_total = user_data["frivolous_total"]
        
        # Optimize budget allocation
        optimized_fixed, optimized_variable, remaining = self._optimize_budget_allocation(
            income=income,
            fixed_costs=fixed_costs,
            variable_expenses=variable_expenses,
            monthly_goal_contribution=monthly_goal_contribution,
            frivolous_total=frivolous_total,
            timeline=timeline
        )
        
        # Format for frontend
        fixed_costs_formatted = [
            {
                "name": list(cost.keys())[0].replace("_", " ").title(),
                "limit": str(list(cost.values())[0])
            } for cost in optimized_fixed
        ]
        
        variable_expenses_formatted = [
            {
                "name": list(expense.keys())[0].replace("_", " ").title(),
                "limit": str(list(expense.values())[0])
            } for expense in optimized_variable
        ]
        
        # Calculate insights
        total_fixed = sum(list(cost.values())[0] for cost in optimized_fixed)
        total_variable = sum(list(expense.values())[0] for expense in optimized_variable)
        savings_rate = (monthly_goal_contribution / income) * 100 if income > 0 else 0
        
        budget_template = {
            "goal_name": goal["goal_name"],
            "goal_type": goal.get("goal_type", "savings"),
            "timeline": timeline,
            "duration_months": duration_months,
            "monthly_goal_contribution": monthly_goal_contribution,
            "income": income,
            "fixed_costs": fixed_costs_formatted,
            "variable_expenses": variable_expenses_formatted,
            "remaining_unallocated": remaining,
            "frivolous_total": frivolous_total,
            "insights": {
                "savings_rate": round(savings_rate, 1),
                "fixed_costs_percentage": round((total_fixed / income) * 100, 1) if income > 0 else 0,
                "variable_costs_percentage": round((total_variable / income) * 100, 1) if income > 0 else 0,
                "estimated_completion_date": self._calculate_completion_date(duration_months),
                "monthly_savings_from_optimization": round(
                    sum(list(exp.values())[0] for exp in user_data["variable_expenses"]) - total_variable, 
                    2
                )
            }
        }
        
        return budget_template
    
    def _calculate_completion_date(self, months: int) -> str:
        """Calculate estimated completion date"""
        from datetime import datetime, timedelta
        completion_date = datetime.now() + timedelta(days=months * 30)
        return completion_date.strftime("%B %Y")
    
    def generate_spending_insights(self) -> Dict:
        """Generate insights about user spending patterns"""
        user_data = self.user_financial_data
        transactions = self.spending_data["added"]
        
        # Calculate spending by category
        category_totals = {}
        for transaction in transactions:
            if "personal_finance_category" in transaction:
                category = transaction["personal_finance_category"]["primary"]
                amount = transaction["amount"]
                category_totals[category] = category_totals.get(category, 0) + amount
        
        # Sort categories by spending
        sorted_categories = sorted(category_totals.items(), key=lambda x: x[1], reverse=True)
        
        # Calculate frivolous spending percentage
        total_spending = sum(category_totals.values())
        frivolous_percentage = (user_data["frivolous_total"] * user_data["months_span"] / total_spending * 100) if total_spending > 0 else 0
        
        insights = {
            "top_spending_categories": [
                {"category": cat, "amount": round(amt / user_data["months_span"], 2)} 
                for cat, amt in sorted_categories[:5]
            ],
            "frivolous_spending_percentage": round(frivolous_percentage, 1),
            "potential_monthly_savings": round(user_data["frivolous_total"] * 0.7, 2),  # 70% of frivolous spending
            "recommendations": self._generate_recommendations(category_totals, user_data)
        }
        
        return insights
    
    def _generate_recommendations(self, category_totals: Dict, user_data: Dict) -> List[str]:
        """Generate personalized spending recommendations"""
        recommendations = []
        
        # Check frivolous spending
        if user_data["frivolous_total"] > user_data["income"] * 0.1:
            recommendations.append(
                f"Your frivolous spending (${user_data['frivolous_total']:.2f}/month) is over 10% of income. "
                "Consider reducing entertainment and dining out expenses."
            )
        
        # Check specific categories
        income = user_data["income"]
        for category, total in category_totals.items():
            monthly_amount = total / user_data["months_span"]
            percentage = (monthly_amount / income * 100) if income > 0 else 0
            
            if category == "FOOD_AND_DRINK" and percentage > 15:
                recommendations.append(
                    f"Food & Drink spending is {percentage:.1f}% of income. "
                    "Try meal planning and cooking at home more often."
                )
            elif category == "ENTERTAINMENT" and percentage > 10:
                recommendations.append(
                    f"Entertainment spending is {percentage:.1f}% of income. "
                    "Look for free or low-cost entertainment options."
                )
            elif category == "TRANSPORTATION" and percentage > 20:
                recommendations.append(
                    f"Transportation costs are {percentage:.1f}% of income. "
                    "Consider carpooling or public transit options."
                )
        
        # Add general recommendations if none specific
        if not recommendations:
            recommendations.append("Your spending seems balanced. Consider increasing your savings rate if possible.")
        
        return recommendations[:3]  # Return top 3 recommendations


# Updated function to be used in main.py
async def generate_budget_template(goal_name: str, timeline: str, duration_months: int, goals: List[Dict] = None) -> Dict:
    """Legacy function for compatibility - use BudgetTemplateGenerator for new code"""
    with open("testing_data/transactions/transaction_data.json", "r") as f:
        spending_data = json.load(f)
    
    generator = BudgetTemplateGenerator(spending_data)
    
    goal = next((g for g in goals if g["goal_name"] == goal_name), None)
    if not goal:
        raise ValueError(f"Goal with name {goal_name} not found")
    
    return await generator.generate_single_budget_template(goal, timeline, duration_months)