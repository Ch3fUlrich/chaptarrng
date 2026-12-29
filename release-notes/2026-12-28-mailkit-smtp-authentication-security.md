---
category: security
audience: users, operators
area: notifications
action: none
breaking: false
---
Updated email notifications to MailKit 5.2.1, which rejects premature SMTP SASL success responses before server signature verification. This hardens authenticated email delivery against servers that send invalid early success replies.
