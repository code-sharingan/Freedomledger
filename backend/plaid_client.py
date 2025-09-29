from plaid.api import plaid_api
from plaid.model.item_public_token_exchange_request import ItemPublicTokenExchangeRequest
from plaid.model.transactions_get_request import TransactionsGetRequest
from plaid.model.transactions_get_request_options import TransactionsGetRequestOptions
from plaid.model.products import Products
from plaid.model.country_code import CountryCode
from plaid.model.sandbox_public_token_create_request import SandboxPublicTokenCreateRequest
from plaid.model.sandbox_public_token_create_request_options import SandboxPublicTokenCreateRequestOptions
from plaid.model.transactions_get_response import TransactionsGetResponse
from plaid.model.link_token_create_request import LinkTokenCreateRequest
from plaid.model.liabilities_get_request import LiabilitiesGetRequest
from plaid.model.accounts_get_request import AccountsGetRequest
from plaid.configuration import Configuration
from plaid.api_client import ApiClient
import os
from dotenv import load_dotenv
from plaid.api import plaid_api
from plaid.configuration import Configuration
from plaid.api_client import ApiClient


load_dotenv(dotenv_path=".env.local", override=True)

# Determine Plaid environment from env var
plaid_env = os.getenv("PLAID_ENV", "sandbox")
if plaid_env == "production":
    plaid_host = "https://production.plaid.com"
elif plaid_env == "development":
    plaid_host = "https://development.plaid.com"
else:
    plaid_host = "https://sandbox.plaid.com"

configuration = Configuration(
    host=plaid_host,
    api_key={
        'clientId': os.getenv("PLAID_CLIENT_ID"),
        'secret': os.getenv("PLAID_SECRET"),
    }
)


api_client = ApiClient(configuration)
client = plaid_api.PlaidApi(api_client)