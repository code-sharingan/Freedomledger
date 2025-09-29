import os
import ssl
import smtplib
import time
from email.message import EmailMessage
from typing import Optional
import logging

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Environment variables
USER = os.environ.get("GMAIL_USER")
APP_PWD = os.environ.get("GMAIL_APP_PASSWORD")
FROM_NAME = os.getenv("MAIL_FROM_NAME", "Freedom Ledger")

def send_email(to: str, subject: str, html: str, text: Optional[str] = None) -> bool:
    """
    Send an email using Gmail SMTP with app password authentication.
    
    Args:
        to: Recipient email address
        subject: Email subject line
        html: HTML content of the email
        text: Plain text fallback (optional)
    
    Returns:
        bool: True if email was sent successfully, False otherwise
    """
    if not USER or not APP_PWD:
        logger.error("Gmail credentials not configured. Please set GMAIL_USER and GMAIL_APP_PASSWORD environment variables.")
        return False
    
    try:
        msg = EmailMessage()
        msg["From"] = f"{FROM_NAME} <{USER}>"
        msg["To"] = to
        msg["Subject"] = subject
        msg.set_content(text or "View this message in an HTML-capable client.")
        msg.add_alternative(html, subtype="html")

        context = ssl.create_default_context()
        
        # Retry logic with exponential backoff
        for attempt in range(3):
            try:
                with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=context) as server:
                    server.login(USER, APP_PWD)
                    server.send_message(msg)
                return True
            except smtplib.SMTPException as smtp_error:
                if attempt == 2:
                    logger.error("Failed to send email after 3 attempts")
                    return False
                time.sleep(2 ** attempt)  # Exponential backoff
    except Exception as e:
        logger.error("Unexpected error sending email")
        return False

def send_invitation_email(recipient_email: str, sender_name: str, invitation_type: str = "advisor_client") -> bool:
    """
    Send an invitation notification email.
    
    Args:
        recipient_email: Email address of the person receiving the invitation
        sender_name: Name of the person sending the invitation
        invitation_type: Type of invitation (defaults to "advisor_client")
    
    Returns:
        bool: True if email was sent successfully, False otherwise
    """
    subject = f"You have received an invitation from {sender_name} - Freedom Ledger"
    
    html_content = f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="utf-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Freedom Ledger Invitation</title>
        <style>
            body {{
                font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
                line-height: 1.6;
                color: #333;
                max-width: 600px;
                margin: 0 auto;
                padding: 20px;
            }}
            .header {{
                background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
                color: white;
                padding: 30px;
                text-align: center;
                border-radius: 10px 10px 0 0;
            }}
            .content {{
                background: white;
                padding: 40px 30px;
                border: 1px solid #e0e0e0;
                border-radius: 0 0 10px 10px;
            }}
            .invitation-box {{
                background: #f8f9fa;
                border-left: 4px solid #667eea;
                padding: 20px;
                margin: 20px 0;
                border-radius: 5px;
            }}
            .footer {{
                text-align: center;
                margin-top: 30px;
                padding-top: 20px;
                border-top: 1px solid #e0e0e0;
                color: #666;
                font-size: 14px;
            }}
            .logo {{
                font-size: 24px;
                font-weight: bold;
                margin-bottom: 10px;
            }}
        </style>
    </head>
    <body>
        <div class="header">
            <div class="logo">Freedom Ledger</div>
            <p>Financial Freedom Through Smart Management</p>
        </div>
        
        <div class="content">
            <h2>You've received an invitation!</h2>
            
            <div class="invitation-box">
                <h3>Invitation Details</h3>
                <p><strong>From:</strong> {sender_name}</p>
                <p><strong>Type:</strong> {"Advisor-Client Relationship" if invitation_type == "advisor_client" else invitation_type.replace("_", " ").title()}</p>
            </div>
            
            <p>You have received an invitation to connect on Freedom Ledger. This invitation allows you to:</p>
            
            <ul>
                <li>Connect with your financial advisor</li>
                <li>Share financial insights and goals</li>
                <li>Collaborate on budgeting and financial planning</li>
                <li>Track your progress together</li>
            </ul>
            
            <p><strong>Next Steps:</strong></p>
            <p>Please log in to your Freedom Ledger account to view and respond to this invitation. You can accept or decline the invitation from your dashboard.</p>
            
            <p>If you don't have a Freedom Ledger account yet, you'll need to sign up first to view this invitation.</p>
        </div>
        
        <div class="footer">
            <p>This is an automated message from Freedom Ledger. Please do not reply to this email.</p>
            <p>© 2024 Freedom Ledger. All rights reserved.</p>
        </div>
    </body>
    </html>
    """
    
    text_content = f"""
    Freedom Ledger - Invitation Received
    
    You've received an invitation from {sender_name}!
    
    Invitation Details:
    - From: {sender_name}
    - Type: {"Advisor-Client Relationship" if invitation_type == "advisor_client" else invitation_type.replace("_", " ").title()}
    
    You have received an invitation to connect on Freedom Ledger. This invitation allows you to:
    - Connect with your financial advisor
    - Share financial insights and goals
    - Collaborate on budgeting and financial planning
    - Track your progress together
    
    Next Steps:
    Please log in to your Freedom Ledger account to view and respond to this invitation. You can accept or decline the invitation from your dashboard.
    
    If you don't have a Freedom Ledger account yet, you'll need to sign up first to view this invitation.
    
    This is an automated message from Freedom Ledger. Please do not reply to this email.
    © 2024 Freedom Ledger. All rights reserved.
    """
    
    return send_email(recipient_email, subject, html_content, text_content)
