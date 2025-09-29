import pandas as pd
import json
import datetime
import numpy as np

class future_spending:
    @staticmethod
    def predict_current_month(json_data):
        df = pd.json_normalize(json_data['added'])
        df = df[['date', 'amount']].copy()
        df = df[df['year'] == datetime.datetime.now().year]
        weekly_spending = df.groupby('month')['amount'].sum().reset_index()
        weekly_spending = weekly_spending[weekly_spending['month'] < datetime.datetime.now().month]
        mymodel = np.poly1d(np.polyfit(weekly_spending['month'], weekly_spending['amount'], 2))
        return max(mymodel(datetime.datetime.now().month), 0)
