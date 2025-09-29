import json


class frivolous_classifier:

  weights = {"Intercept":-2.00923058,
           "Amount": 7.36499877e-04,
           "ENTERTAINMENT": 4.16408676e+00,
           "FOOD_AND_DRINK": 2.75636458e+00,
           "GENERAL_MERCHANDISE": 4.41615242e+00,
           "GENERAL_SERVICES":-1.50825679e+00,
           "GOVERNMENT_AND_NON_PROFIT":-1.41392525e+00,
           "HOME_IMPROVEMENT":-1.71768304e+00,
           "LOAN_PAYMENTS":-1.52397239e+00,
           "MEDICAL":-1.51674346e+00,
           "PERSONAL_CARE": 4.33961767e+00,
           "RENT_AND_UTILITIES": -1.60570656e+00,
           "TRANSFER_IN":-1.68584338e+00,
           "TRANSFER_OUT":-1.51859825e+00,
           "TRANSPORTATION":-1.69704173e+00,
           "TRAVEL": 4.24450184e+00}
  
  @staticmethod
  def classify(json_data):
    for entry in json_data["added"]:#this may need to change to transactions
      category = entry["personal_finance_category"]["primary"]
      amount = entry["amount"]
      if category in frivolous_classifier.weights:
        guess = frivolous_classifier.weights["Intercept"] + amount*frivolous_classifier.weights["Amount"] + frivolous_classifier.weights[category]
      if category in frivolous_classifier.weights:
        guess = frivolous_classifier.weights["Intercept"] + amount*frivolous_classifier.weights["Amount"] + frivolous_classifier.weights[category]
        if guess > 0:
          label = 1
        else:
          label=0
      else:
        label = 0
      entry['frivolous'] = label
    return json_data