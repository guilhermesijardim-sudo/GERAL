import os
from dotenv import load_dotenv
from facebook_business.api import FacebookAdsApi
from facebook_business.adobjects.adaccount import AdAccount
from facebook_business.adobjects.user import User

load_dotenv()

ACCESS_TOKEN = os.getenv("META_ACCESS_TOKEN")


def connect():
    FacebookAdsApi.init(access_token=ACCESS_TOKEN)
    me = User(fbid="me")
    info = me.api_get(fields=["name", "id"])
    print(f"Conectado como: {info['name']} (ID: {info['id']})")
    return info


def get_ad_accounts():
    FacebookAdsApi.init(access_token=ACCESS_TOKEN)
    me = User(fbid="me")
    accounts = me.get_ad_accounts(fields=[
        AdAccount.Field.id,
        AdAccount.Field.name,
        AdAccount.Field.account_status,
        AdAccount.Field.currency,
        AdAccount.Field.spend_cap,
        AdAccount.Field.amount_spent,
    ])
    return list(accounts)


def get_campaigns(ad_account_id):
    from facebook_business.adobjects.campaign import Campaign
    FacebookAdsApi.init(access_token=ACCESS_TOKEN)
    account = AdAccount(ad_account_id)
    campaigns = account.get_campaigns(fields=[
        Campaign.Field.id,
        Campaign.Field.name,
        Campaign.Field.status,
        Campaign.Field.objective,
        Campaign.Field.daily_budget,
        Campaign.Field.lifetime_budget,
    ])
    return list(campaigns)


if __name__ == "__main__":
    print("=== Conectando ao Meta Ads ===")
    user_info = connect()

    print("\n=== Contas de Anúncios ===")
    accounts = get_ad_accounts()
    if not accounts:
        print("Nenhuma conta de anúncios encontrada.")
    for acc in accounts:
        print(f"  - {acc['name']} | ID: {acc['id']} | Status: {acc.get('account_status')}")

        print(f"\n  Campanhas de {acc['name']}:")
        try:
            campaigns = get_campaigns(acc["id"])
            if not campaigns:
                print("    Nenhuma campanha encontrada.")
            for c in campaigns:
                print(f"    * {c['name']} | Status: {c.get('status')} | Objetivo: {c.get('objective')}")
        except Exception as e:
            print(f"    Erro ao buscar campanhas: {e}")
