"""
gathering.py
================================
A partir de datos recopilados en https://empresite.eleconomista.es/,
recoge para cada empresa información pública.

Fuentes (todas públicas, consultas pasivas):
  1. https://empresite.eleconomista.es/: empresa, sector, tamaño, grupo y web. Solo empresas activas con web.
  2. DNS de su dominio: registros que la propia empresa publica (correo, SPF, DMARC, DKIM y unos pocos
     subdominios típicos de Microsoft, correo propio, acceso remoto e inicio de sesión).
  3. Microsoft: sus páginas públicas de inicio de sesión dicen si el dominio usa Microsoft 365.
  4. Su web oficial: la página de inicio y, como mucho, 10 páginas más (certificaciones y ofertas de empleo),
     sin entrar en LinkedIn, InfoJobs ni otros portales.
  5. Certificate Transparency (crt.sh): registro público de los certificados web emitidos para su dominio.
  6. Red de cada IP (servicio público de Team Cymru, con datos de los registros oficiales de internet):
     para distinguir servidores propios de la nube.

Uso ético: no escanea puertos, no prueba contraseñas, no recoge datos de personas.
Guarda cada respuesta (.cache_dominios) para no repetir consultas.

Uso
---
    pip install dnspython requests pandas openpyxl
    python datos_empresas_hornetsecurity.py data.xlsx
    python datos_empresas_hornetsecurity.py "data.xlsx" -o Datos_empresas.xlsx
    python datos_empresas_hornetsecurity.py data.xlsx --solo-excel     # sin consultar nada (caché)
    python datos_empresas_hornetsecurity.py data.xlsx --limit 20       # prueba rápida
    python datos_empresas_hornetsecurity.py data.xlsx --no-crtsh       # sin crt.sh (lo más lento)

Si lo paras (Ctrl+C), al volver a lanzarlo continúa donde lo dejó. Salida: Excel con las hojas Datos y Leyenda.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import string
import sys
import threading
import time
import urllib.robotparser
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from html import unescape
from pathlib import Path
from urllib.parse import urljoin, urlparse

if sys.version_info < (3, 9):
    sys.exit("Este script necesita Python 3.9 o superior.")

try:
    import dns.exception
    import dns.rdatatype
    import dns.resolver
    import pandas as pd
    import requests
except ImportError as _e:  # pragma: no cover
    sys.exit(f"Falta la librería '{_e.name}'. Instálala con:\n"
             f"    pip install dnspython requests pandas openpyxl")

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(errors="replace")
    except Exception:
        pass

# --------------------------------------------------------------------------------------
# Configuración
# --------------------------------------------------------------------------------------

MS_LOGIN = "https://login.microsoftonline.com"
CRTSH = "https://crt.sh"
DEFAULT_RESOLVERS = ["1.1.1.1", "8.8.8.8", "9.9.9.9"]
USER_AGENT = ("Mozilla/5.0 (compatible; proyecto-educativo-dominios/1.0; consulta pasiva de informacion publica)")

APEX_TYPES = ["A", "MX", "NS", "TXT"]

PROBES = [  # solo subdominios que delatan Microsoft, servidores propios, acceso remoto o inicio de sesión
    "www", "mail", "webmail", "owa", "exchange", "autodiscover", "outlook", "smtp", "correo",
    "remote", "vpn", "sslvpn", "acceso", "teletrabajo", "adfs", "sts", "fs", "sso", "login", "auth",
    "citrix", "ctx", "storefront", "rdweb", "rdgateway", "rds", "vdi", "horizon", "gp", "globalprotect",
    "fortigate", "lyncdiscover", "sip", "meet", "dialin", "enterpriseenrollment", "enterpriseregistration",
    "msoid", "sharepoint", "vcenter", "backup", "ftp", "sftp",
]

DKIM_SELECTORS = ["selector1", "selector2", "google", "k1", "k2", "s1", "s2", "default",
                  "dkim", "mail", "mandrill", "everlytickey1", "zendesk1", "mxvault"]

SRV_NAMES = ["_sipfederationtls._tcp", "_autodiscover._tcp"]  # Teams y Exchange

MAX_CRT_SUBS = 3000        # subdominios de crt.sh que se guardan por dominio
MAX_RESOLVE_SUBS = 40      # subdominios "interesantes" de crt.sh que se resuelven

# --------------------------------------------------------------------------------------
# Tablas de clasificación (subcadena -> (nombre, tipo)). Se aplica la primera que encaje.
# --------------------------------------------------------------------------------------
MX_PROVIDERS = [
    ("mail.protection.outlook.com", "Microsoft 365", "plataforma"),
    ("mx.microsoft", "Microsoft 365", "plataforma"),
    ("outlook.com", "Microsoft 365", "plataforma"),
    ("aspmx.l.google.com", "Google Workspace", "plataforma"),
    ("googlemail.com", "Google Workspace", "plataforma"),
    ("smtp.google.com", "Google Workspace", "plataforma"),
    ("google.com", "Google Workspace", "plataforma"),
    ("ppe-hosted.com", "Proofpoint Essentials", "gateway"),
    ("pphosted.com", "Proofpoint", "gateway"),
    ("mimecast", "Mimecast", "gateway"),
    ("barracudanetworks.com", "Barracuda", "gateway"),
    ("iphmx.com", "Cisco Secure Email", "gateway"),
    ("messagelabs.com", "Broadcom/Symantec Email Security", "gateway"),
    ("trendmicro", "Trend Micro", "gateway"),
    ("sophos.com", "Sophos", "gateway"),
    ("hornetsecurity", "Hornetsecurity", "gateway"),
    ("antispameurope", "Hornetsecurity (antispameurope)", "gateway"),
    ("cloud-security.net", "Hornetsecurity (marca blanca)", "gateway"),
    ("mailcontrol.com", "Forcepoint", "gateway"),
    ("forcepoint", "Forcepoint", "gateway"),
    ("spamtitan", "SpamTitan", "gateway"),
    ("antispamcloud.com", "N-able Mail Assure", "gateway"),
    ("mailspamprotection", "SpamExperts", "gateway"),
    ("spamexperts", "SpamExperts", "gateway"),
    ("mailinblack", "Mailinblack", "gateway"),
    ("esvacloud", "ESVA", "gateway"),
    ("retarus", "Retarus", "gateway"),
    ("libraesva", "Libraesva", "gateway"),
    ("vadesecure", "Vade", "gateway"),
    ("spamina", "Spamina", "gateway"),
    ("everycloud", "EveryCloud", "gateway"),
    ("zerospam", "Zerospam", "gateway"),
    ("trustwave", "Trustwave", "gateway"),
    ("fortimail", "FortiMail", "gateway"),
    ("checkpoint", "Check Point", "gateway"),
    ("zixmail", "Zix", "gateway"),
    ("securence", "Securence", "gateway"),
    ("zoho", "Zoho Mail", "plataforma"),
    ("amazonaws.com", "AWS (SES/WorkMail)", "plataforma"),
    ("icloud.com", "iCloud", "plataforma"),
    ("protonmail", "Proton Mail", "plataforma"),
    ("yandex", "Yandex", "plataforma"),
    ("mx.cloudflare.net", "Cloudflare Email Routing", "relay"),
    ("secureserver.net", "GoDaddy", "hosting"),
    ("emailsrvr.com", "Rackspace", "hosting"),
    ("ovh.net", "OVH", "hosting"),
    ("arsys.es", "Arsys", "hosting"),
    ("ionos", "IONOS", "hosting"),
    ("1and1", "IONOS", "hosting"),
    ("kundenserver", "IONOS", "hosting"),
    ("dinahosting", "Dinahosting", "hosting"),
    ("cdmon", "CDmon", "hosting"),
    ("acens", "acens", "hosting"),
    ("hostalia", "Hostalia", "hosting"),
    ("nominalia", "Nominalia", "hosting"),
    ("raiolanetworks", "Raiola", "hosting"),
    ("dondominio", "DonDominio", "hosting"),
    ("serviciodecorreo.es", "DonDominio", "hosting"),
    ("webempresa", "Webempresa", "hosting"),
    ("hostinger", "Hostinger", "hosting"),
    ("aruba.it", "Aruba", "hosting"),
    ("strato", "Strato", "hosting"),
    ("telefonica", "Telefónica", "hosting"),
]

SPF_INCLUDES = [
    ("spf.protection.outlook.com", "Microsoft 365", "microsoft"),
    ("_spf.google.com", "Google Workspace", "google"),
    ("ppe-hosted.com", "Proofpoint Essentials", "seguridad"),
    ("pphosted.com", "Proofpoint", "seguridad"),
    ("mimecast", "Mimecast", "seguridad"),
    ("messagelabs.com", "Broadcom/Symantec Email Security", "seguridad"),
    ("barracudanetworks.com", "Barracuda", "seguridad"),
    ("iphmx.com", "Cisco Secure Email", "seguridad"),
    ("trendmicro", "Trend Micro", "seguridad"),
    ("sophos", "Sophos", "seguridad"),
    ("hornetsecurity", "Hornetsecurity", "seguridad"),
    ("antispameurope", "Hornetsecurity (antispameurope)", "seguridad"),
    ("cloud-security.net", "Hornetsecurity (marca blanca)", "seguridad"),
    ("mailcontrol.com", "Forcepoint", "seguridad"),
    ("spamtitan", "SpamTitan", "seguridad"),
    ("antispamcloud", "N-able Mail Assure", "seguridad"),
    ("retarus", "Retarus", "seguridad"),
    ("libraesva", "Libraesva", "seguridad"),
    ("vadesecure", "Vade", "seguridad"),
    ("spamina", "Spamina", "seguridad"),
    ("everycloud", "EveryCloud", "seguridad"),
    ("zerospam", "Zerospam", "seguridad"),
    ("salesforce.com", "Salesforce", "saas"),
    ("sendgrid.net", "SendGrid", "marketing"),
    ("mailgun.org", "Mailgun", "marketing"),
    ("mcsv.net", "Mailchimp", "marketing"),
    ("mandrillapp.com", "Mailchimp Transactional", "marketing"),
    ("amazonses.com", "Amazon SES", "cloud"),
    ("zendesk.com", "Zendesk", "saas"),
    ("freshdesk.com", "Freshdesk", "saas"),
    ("hubspot", "HubSpot", "marketing"),
    ("mktomail.com", "Marketo", "marketing"),
    ("pardot", "Pardot", "marketing"),
    ("zoho", "Zoho", "saas"),
    ("sparkpostmail", "SparkPost", "marketing"),
    ("mailjet.com", "Mailjet", "marketing"),
    ("sendinblue", "Brevo", "marketing"),
    ("brevo", "Brevo", "marketing"),
    ("service-now.com", "ServiceNow", "saas"),
    ("servicenow", "ServiceNow", "saas"),
    ("successfactors", "SAP SuccessFactors", "saas"),
    ("workday", "Workday", "saas"),
    ("qualtrics", "Qualtrics", "saas"),
    ("docusign", "DocuSign", "saas"),
    ("atlassian", "Atlassian", "saas"),
    ("oracle", "Oracle", "saas"),
    ("secureserver.net", "GoDaddy", "hosting"),
    ("emailsrvr.com", "Rackspace", "hosting"),
    ("ovh", "OVH", "hosting"),
    ("arsys", "Arsys", "hosting"),
    ("ionos", "IONOS", "hosting"),
    ("1and1", "IONOS", "hosting"),
    ("kundenserver", "IONOS", "hosting"),
    ("dinahosting", "Dinahosting", "hosting"),
    ("cdmon", "CDmon", "hosting"),
    ("acens", "acens", "hosting"),
    ("smtp2go", "SMTP2GO", "marketing"),
    ("postmarkapp", "Postmark", "marketing"),
    ("elasticemail", "Elastic Email", "marketing"),
    ("acumbamail", "Acumbamail", "marketing"),
    ("mdirector", "MDirector", "marketing"),
]

# Se comparan con el NOMBRE del token TXT (lo que va antes de "=" o ":"), nunca con el valor.
TXT_TOKENS = [
    ("ms", "Microsoft 365", "microsoft"),
    ("ms-domain-verification", "Microsoft (verificación de dominio)", "microsoft"),
    ("d365mktkey", "Dynamics 365 Marketing", "microsoft"),
    ("msfpkey", "Microsoft Customer Voice", "microsoft"),
    ("tmes", "Trend Micro", "seguridad"),
    ("duo_sso", "Cisco Duo", "identidad"),
    ("protonmail", "Proton Mail", "saas"),
    ("zoho", "Zoho", "saas"),
    ("openai", "OpenAI (ChatGPT Enterprise)", "saas"),
    ("successfactors", "SAP SuccessFactors", "saas"),
    ("wiz-domain-verification", "Wiz", "seguridad"),
    ("detectify", "Detectify", "seguridad"),
    ("1password", "1Password", "seguridad"),
    ("google-gws-recovery-domain-verification", "Google Workspace", "google"),
    ("google-site-verification", "Google Search Console", "marketing"),
    ("facebook-domain-verification", "Meta", "marketing"),
    ("apple-domain-verification", "Apple (Business Manager / Sign in with Apple)", "apple"),
    ("jamf", "Jamf (gestión de Mac)", "apple"),
    ("citrix", "Citrix Cloud", "citrix"),
    ("teamviewer", "TeamViewer", "acceso_remoto"),
    ("atlassian", "Atlassian", "saas"),
    ("docusign", "DocuSign", "saas"),
    ("adobe-idp-site-verification", "Adobe (identidad empresarial)", "saas"),
    ("adobe-sign", "Adobe Sign", "saas"),
    ("adobe", "Adobe", "saas"),
    ("zoom", "Zoom", "saas"),
    ("slack", "Slack", "saas"),
    ("dropbox", "Dropbox", "saas"),
    ("webex", "Webex", "saas"),
    ("cisco-ci-domain-verification", "Cisco (Webex/Umbrella)", "saas"),
    ("box-domain-verification", "Box", "saas"),
    ("miro", "Miro", "saas"),
    ("smartsheet", "Smartsheet", "saas"),
    ("mongodb", "MongoDB Atlas", "saas"),
    ("stripe", "Stripe", "saas"),
    ("workplace", "Workplace (Meta)", "saas"),
    ("onetrust", "OneTrust", "privacidad"),
    ("hubspot", "HubSpot", "marketing"),
    ("pardot", "Pardot", "marketing"),
    ("brevo", "Brevo", "marketing"),
    ("sendinblue", "Brevo", "marketing"),
    ("mailjet", "Mailjet", "marketing"),
    ("yandex", "Yandex", "marketing"),
    ("pinterest", "Pinterest", "marketing"),
    ("amazonses", "Amazon SES", "cloud"),
    ("globalsign", "GlobalSign", "pki"),
    ("_globalsign", "GlobalSign", "pki"),
    ("digicert", "DigiCert", "pki"),
    ("sectigo", "Sectigo", "pki"),
    ("okta", "Okta", "identidad"),
    ("onelogin", "OneLogin", "identidad"),
    ("duo", "Cisco Duo", "identidad"),
    ("cyberark", "CyberArk", "seguridad"),
    ("knowbe4", "KnowBe4", "seguridad"),
    ("have-i-been-pwned", "Have I Been Pwned", "seguridad"),
    ("zscaler", "Zscaler", "seguridad"),
    ("netskope", "Netskope", "seguridad"),
    ("crowdstrike", "CrowdStrike", "seguridad"),
    ("sentinelone", "SentinelOne", "seguridad"),
    ("proofpoint", "Proofpoint", "seguridad"),
    ("mimecast", "Mimecast", "seguridad"),
    ("sophos", "Sophos", "seguridad"),
    ("kaspersky", "Kaspersky", "seguridad"),
    ("bitdefender", "Bitdefender", "seguridad"),
    ("trendmicro", "Trend Micro", "seguridad"),
    ("mcafee", "McAfee/Trellix", "seguridad"),
    ("trellix", "Trellix", "seguridad"),
    ("forcepoint", "Forcepoint", "seguridad"),
    ("barracuda", "Barracuda", "seguridad"),
    ("fortinet", "Fortinet", "seguridad"),
    ("paloalto", "Palo Alto Networks", "seguridad"),
    ("checkpoint", "Check Point", "seguridad"),
    ("wiz", "Wiz", "seguridad"),
    ("tenable", "Tenable", "seguridad"),
    ("qualys", "Qualys", "seguridad"),
    ("rapid7", "Rapid7", "seguridad"),
    ("darktrace", "Darktrace", "seguridad"),
    ("hornetsecurity", "Hornetsecurity", "seguridad"),
    ("vadesecure", "Vade", "seguridad"),
    ("abnormal", "Abnormal Security", "seguridad"),
    ("ironscales", "IRONSCALES", "seguridad"),
    ("avanan", "Avanan (Check Point)", "seguridad"),
    ("cofense", "Cofense", "seguridad"),
    ("egress", "Egress", "seguridad"),
    ("hornetsecurity", "Hornetsecurity", "seguridad"),
    ("spamina", "Spamina", "seguridad"),
    ("vade", "Vade", "seguridad"),
    ("sosafe", "SoSafe", "seguridad"),
    ("hoxhunt", "Hoxhunt", "seguridad"),
    ("veeam", "Veeam", "seguridad"),
    ("acronis", "Acronis", "seguridad"),
    ("avepoint", "AvePoint", "seguridad"),
    ("keepit", "Keepit", "seguridad"),
    ("druva", "Druva", "seguridad"),
]

SERVICE_CNAMES = [
    ("mail.protection.outlook.com", "Exchange Online", "microsoft"),
    ("outlook.com", "Microsoft 365 (Exchange Online)", "microsoft"),
    ("office.com", "Microsoft 365", "microsoft"),
    ("office365.com", "Microsoft 365", "microsoft"),
    ("lync.com", "Teams / Skype Online", "microsoft"),
    ("manage.microsoft.com", "Intune", "microsoft"),
    ("enterpriseregistration.windows.net", "Entra ID (registro de dispositivos)", "microsoft"),
    ("microsoftonline", "Microsoft Entra ID", "microsoft"),
    ("sharepoint.com", "SharePoint Online", "microsoft"),
    ("dynamics.com", "Dynamics 365", "microsoft"),
    ("powerappsportals.com", "Power Pages", "microsoft"),
    ("azurewebsites.net", "Azure App Service", "cloud"),
    ("cloudapp.azure.com", "Azure (VM)", "cloud"),
    ("cloudapp.net", "Azure", "cloud"),
    ("trafficmanager.net", "Azure Traffic Manager", "cloud"),
    ("azurefd.net", "Azure Front Door", "cdn_waf"),
    ("azureedge.net", "Azure CDN", "cdn_waf"),
    ("core.windows.net", "Azure Storage", "cloud"),
    ("cloudfront.net", "AWS CloudFront", "cdn_waf"),
    ("elb.amazonaws.com", "AWS ELB", "cloud"),
    ("amazonaws.com", "AWS", "cloud"),
    ("googlehosted.com", "Google (Sites/App Engine)", "google"),
    ("edgekey.net", "Akamai", "cdn_waf"),
    ("akamaiedge.net", "Akamai", "cdn_waf"),
    ("edgesuite.net", "Akamai", "cdn_waf"),
    ("cdn.cloudflare.net", "Cloudflare", "cdn_waf"),
    ("fastly", "Fastly", "cdn_waf"),
    ("incapdns.net", "Imperva", "seguridad"),
    ("impervadns.net", "Imperva", "seguridad"),
    ("sucuri.net", "Sucuri", "seguridad"),
    ("zscaler", "Zscaler", "seguridad"),
    ("fortiweb", "FortiWeb Cloud", "seguridad"),
    ("barracuda", "Barracuda", "seguridad"),
    ("mimecast", "Mimecast", "seguridad"),
    ("pphosted", "Proofpoint", "seguridad"),
    ("okta.com", "Okta", "identidad"),
    ("oktapreview.com", "Okta", "identidad"),
    ("onelogin.com", "OneLogin", "identidad"),
    ("auth0.com", "Auth0", "identidad"),
    ("pingone", "Ping Identity", "identidad"),
    ("pingidentity", "Ping Identity", "identidad"),
    ("citrixcloud", "Citrix Cloud", "citrix"),
    ("zendesk.com", "Zendesk", "saas"),
    ("freshdesk.com", "Freshdesk", "saas"),
    ("atlassian.net", "Atlassian", "saas"),
    ("service-now.com", "ServiceNow", "saas"),
    ("force.com", "Salesforce", "saas"),
    ("salesforce.com", "Salesforce", "saas"),
    ("hubspot", "HubSpot", "saas"),
    ("hs-sites", "HubSpot", "saas"),
    ("myshopify.com", "Shopify", "saas"),
    ("shopify", "Shopify", "saas"),
    ("wixdns.net", "Wix", "saas"),
    ("squarespace.com", "Squarespace", "saas"),
    ("wpengine.com", "WP Engine", "saas"),
    ("github.io", "GitHub Pages", "saas"),
    ("netlify", "Netlify", "saas"),
    ("vercel", "Vercel", "saas"),
    ("herokudns.com", "Heroku", "saas"),
    ("successfactors", "SAP SuccessFactors", "saas"),
    ("ondemand.com", "SAP Cloud", "saas"),
    ("workday", "Workday", "saas"),
    ("mktoweb.com", "Marketo", "saas"),
    ("pardot", "Pardot", "saas"),
    ("unbounce", "Unbounce", "saas"),
    ("statuspage.io", "Statuspage", "saas"),
    ("sendgrid.net", "SendGrid", "saas"),
    ("mailgun.org", "Mailgun", "saas"),
    ("qualtrics", "Qualtrics", "saas"),
    ("docusign.net", "DocuSign", "saas"),
    ("webex.com", "Webex", "saas"),
    ("zoom.us", "Zoom", "saas"),
    ("personio", "Personio", "saas"),
    ("bamboohr", "BambooHR", "saas"),
    ("cornerstoneondemand", "Cornerstone", "saas"),
]

NS_PROVIDERS = [
    ("cloudflare.com", "Cloudflare"), ("awsdns", "AWS Route 53"), ("azure-dns", "Azure DNS"),
    ("domaincontrol.com", "GoDaddy"), ("googledomains.com", "Google"), ("google.com", "Google Cloud DNS"),
    ("akam.net", "Akamai"), ("ultradns", "UltraDNS (Vercara)"), ("dynect.net", "Oracle Dyn"),
    ("nsone.net", "NS1"), ("cscdns", "CSC"), ("markmonitor", "MarkMonitor"), ("comlaude", "Com Laude"),
    ("netnames.net", "NetNames (CSC)"), ("safebrands", "Safebrands"), ("brandshelter", "Brandshelter"),
    ("f5cloudservices", "F5 DNS"), ("foundationdns", "Cloudflare Foundation DNS"), ("amzndns", "Amazon"),
    ("arsys.es", "Arsys"), ("dinahosting", "Dinahosting"), ("cdmon", "CDmon"), ("ovh.net", "OVH"),
    ("ui-dns", "IONOS"), ("ionos", "IONOS"), ("nominalia", "Nominalia"), ("acens", "acens"),
    ("telefonica", "Telefónica"), ("raiolanetworks", "Raiola"), ("hostalia", "Hostalia"),
    ("gandi.net", "Gandi"), ("dondominio", "DonDominio"), ("dns-parking", "Hostinger"),
    ("hostinger", "Hostinger"), ("webempresa", "Webempresa"), ("aruba.it", "Aruba"),
    ("register.it", "Register.it"), ("strato", "Strato"), ("digitalocean", "DigitalOcean"),
    ("hetzner", "Hetzner"), ("wixdns", "Wix"), ("squarespacedns", "Squarespace"),
    ("registrar-servers.com", "Namecheap"),
]

DMARC_VENDORS = [
    ("dmarcian", "dmarcian"), ("valimail", "Valimail"), ("agari", "Agari"), ("ondmarc", "Red Sift OnDMARC"),
    ("redsift", "Red Sift OnDMARC"), ("easydmarc", "EasyDMARC"), ("dmarcanalyzer", "DMARC Analyzer (Mimecast)"),
    ("proofpoint", "Proofpoint EFD"), ("uriports", "URIports"), ("powerdmarc", "PowerDMARC"),
    ("mailhardener", "Mailhardener"), ("sendmarc", "Sendmarc"), ("cloudflare", "Cloudflare DMARC"),
    ("mxtoolbox", "MxToolbox"), ("fraudmarc", "Fraudmarc"), ("dmarcly", "DMARCLY"),
    ("postmarkapp", "Postmark"), ("250ok", "Validity"), ("returnpath", "Validity"), ("glockapps", "GlockApps"),
    ("mimecast", "Mimecast"), ("barracuda", "Barracuda"), ("hornetsecurity", "Hornetsecurity"),
    ("vadesecure", "Vade"),
]

ASN_MAP = [
    ("MICROSOFT", "Microsoft/Azure", "cloud"), ("AMAZON", "AWS", "cloud"), ("GOOGLE", "Google Cloud", "cloud"),
    ("ORACLE", "Oracle Cloud", "cloud"), ("ALIBABA", "Alibaba Cloud", "cloud"), ("IBM", "IBM Cloud", "cloud"),
    ("CLOUDFLARE", "Cloudflare", "cdn_waf"), ("AKAMAI", "Akamai", "cdn_waf"), ("FASTLY", "Fastly", "cdn_waf"),
    ("INCAPSULA", "Imperva", "cdn_waf"), ("IMPERVA", "Imperva", "cdn_waf"), ("SUCURI", "Sucuri", "cdn_waf"),
    ("ZSCALER", "Zscaler", "seguridad"), ("PROOFPOINT", "Proofpoint", "seguridad"),
    ("MIMECAST", "Mimecast", "seguridad"), ("BARRACUDA", "Barracuda", "seguridad"),
    ("FORTINET", "Fortinet", "seguridad"), ("DIGITALOCEAN", "DigitalOcean", "hosting"),
    ("HETZNER", "Hetzner", "hosting"), ("OVH", "OVH", "hosting"), ("ARSYS", "Arsys", "hosting"),
    ("IONOS", "IONOS", "hosting"), ("1&1", "IONOS", "hosting"), ("DINAHOSTING", "Dinahosting", "hosting"),
    ("CDMON", "CDmon", "hosting"), ("RAIOLA", "Raiola", "hosting"), ("ACENS", "acens", "hosting"),
    ("GODADDY", "GoDaddy", "hosting"), ("WPENGINE", "WP Engine", "hosting"), ("LINODE", "Linode", "hosting"),
    ("HOSTINGER", "Hostinger", "hosting"), ("STRATO", "Strato", "hosting"), ("ARUBA", "Aruba", "hosting"),
    ("SQUARESPACE", "Squarespace", "saas"), ("WIX", "Wix", "saas"), ("SHOPIFY", "Shopify", "saas"),
    ("HUBSPOT", "HubSpot", "saas"), ("SALESFORCE", "Salesforce", "saas"), ("AUTOMATTIC", "WordPress.com", "saas"),
    ("INTERXION", "Interxion/Digital Realty", "datacenter"), ("EQUINIX", "Equinix", "datacenter"),
    ("NTT", "NTT", "datacenter"), ("TELEFONICA", "Telefónica", "isp"), ("ORANGE", "Orange", "isp"),
    ("JAZZTEL", "Orange", "isp"), ("VODAFONE", "Vodafone", "isp"), ("COLT", "Colt", "isp"),
    ("LEVEL3", "Lumen", "isp"), ("LUMEN", "Lumen", "isp"), ("EUSKALTEL", "Euskaltel", "isp"),
    ("R CABLE", "R Cable", "isp"), ("TELECABLE", "Telecable", "isp"), ("MASMOVIL", "MásMóvil", "isp"),
    ("AIRE NETWORKS", "Aire Networks", "isp"), ("ADAMO", "Adamo", "isp"), ("CABLEWORLD", "Cableworld", "isp"),
    ("REDIRIS", "RedIRIS", "isp"), ("TELIA", "Telia", "isp"), ("BRITISH TELECOM", "BT", "isp"),
    ("DEUTSCHE TELEKOM", "Deutsche Telekom", "isp"), ("SWISSCOM", "Swisscom", "isp"),
]

# Palabras en los nombres de subdominio -> categorías
CATEGORY_TOKENS = {
    "acceso_remoto": {"vpn", "sslvpn", "remote", "remoto", "acceso", "teletrabajo", "anyconnect",
                      "globalprotect", "gp", "fortigate", "fortivpn", "pulse", "ivanti", "netscaler",
                      "citrix", "ctx", "xenapp", "xendesktop", "storefront", "rdweb", "rdgateway", "rdg",
                      "rds", "rdp", "tsweb", "vdi", "horizon", "sonicwall", "ztna", "openvpn", "asa"},
    "microsoft": {"owa", "exchange", "autodiscover", "mapi", "ews", "activesync", "eas", "adfs", "sts",
                  "lync", "lyncdiscover", "skype", "sharepoint", "sccm", "wsus", "kms", "msoid",
                  "enterpriseenrollment", "enterpriseregistration", "dynamics", "navision", "intune",
                  "o365", "m365", "office365", "teams", "dialin"},
    "identidad": {"adfs", "sts", "sso", "idp", "login", "auth", "okta", "saml", "iam", "mfa",
                  "onelogin", "keycloak", "cas", "identity", "fs"},
    "correo": {"mail", "webmail", "smtp", "imap", "pop", "pop3", "mx", "correo", "relay", "mta",
               "owa", "exchange", "autodiscover"},
    "infra_expuesta": {"vcenter", "esx", "esxi", "vsphere", "veeam", "backup", "hyperv", "nakivo", "altaro",
                       "nas", "synology",
                       "qnap", "ilo", "idrac", "ipmi", "firewall", "fw", "proxy", "ldap", "dc",
                       "ntp", "nvr", "scada", "printer", "kvm", "ftp", "sftp"},
    "desarrollo": {"jira", "confluence", "git", "gitlab", "jenkins", "sonar", "sonarqube", "nexus",
                   "artifactory", "grafana", "kibana", "elastic", "k8s", "kubernetes", "rancher",
                   "registry", "harbor", "argocd", "dev", "test", "testing", "staging", "stage",
                   "uat", "pre", "preprod", "qa", "sandbox", "demo", "api"},
    "negocio": {"sap", "erp", "crm", "sage", "oracle", "ebs", "hcm", "portal", "extranet", "intranet",
                "b2b", "edi", "proveedores", "clientes", "empleados", "rrhh", "nomina", "sga", "mes",
                "helpdesk", "soporte", "tienda", "shop"},
    "seguridad": {"fortimail", "fortiweb", "fortianalyzer", "fortimanager", "paloalto", "checkpoint",
                  "zscaler", "sophos", "barracuda", "kaspersky", "eset", "symantec", "mcafee", "trellix",
                  "crowdstrike", "sentinelone", "umbrella", "proofpoint", "mimecast", "imperva", "waf",
                  "siem", "soc", "splunk", "qradar", "darktrace", "cyberark", "tenable", "nessus",
                  "qualys", "rapid7", "defender", "wazuh", "bitdefender", "trend", "veeam", "acronis",
                  "commvault", "rubrik", "cohesity", "datto", "nakivo", "altaro", "knowbe4",
                  "arcserve", "druva", "hornet", "hornetsecurity", "spamina", "sosafe", "hoxhunt"},
}
CATEGORIAS_UTILES = {"acceso_remoto", "microsoft", "identidad", "seguridad", "infra_expuesta", "correo"}
CATEGORY_PRIORITY = ["acceso_remoto", "microsoft", "identidad", "seguridad", "infra_expuesta",
                     "correo", "negocio", "desarrollo"]

REMOTE_VENDORS = {
    "forti": "Fortinet", "fortigate": "Fortinet", "fortivpn": "Fortinet", "fortinet": "Fortinet",
    "globalprotect": "Palo Alto GlobalProtect", "gp": "Palo Alto GlobalProtect (posible)",
    "anyconnect": "Cisco AnyConnect", "asa": "Cisco ASA (posible)", "pulse": "Ivanti/Pulse Secure",
    "ivanti": "Ivanti", "netscaler": "Citrix NetScaler", "citrix": "Citrix", "ctx": "Citrix",
    "xenapp": "Citrix", "xendesktop": "Citrix", "storefront": "Citrix", "rdweb": "Microsoft RDS",
    "rdgateway": "Microsoft RDS", "rdg": "Microsoft RDS", "rds": "Microsoft RDS", "rdp": "Microsoft RDS",
    "tsweb": "Microsoft RDS", "horizon": "VMware Horizon", "sonicwall": "SonicWall",
    "openvpn": "OpenVPN", "checkpoint": "Check Point", "zscaler": "Zscaler",
}

SECURITY_SUB_VENDORS = {
    "fortimail": "Fortinet", "fortiweb": "Fortinet", "fortianalyzer": "Fortinet", "fortimanager": "Fortinet",
    "paloalto": "Palo Alto Networks", "checkpoint": "Check Point", "zscaler": "Zscaler", "sophos": "Sophos",
    "barracuda": "Barracuda", "kaspersky": "Kaspersky", "eset": "ESET", "symantec": "Broadcom/Symantec",
    "mcafee": "McAfee/Trellix", "trellix": "Trellix", "crowdstrike": "CrowdStrike",
    "sentinelone": "SentinelOne", "umbrella": "Cisco Umbrella", "proofpoint": "Proofpoint",
    "mimecast": "Mimecast", "imperva": "Imperva", "splunk": "Splunk", "qradar": "IBM QRadar",
    "darktrace": "Darktrace", "cyberark": "CyberArk", "tenable": "Tenable", "nessus": "Tenable",
    "qualys": "Qualys", "rapid7": "Rapid7", "wazuh": "Wazuh", "bitdefender": "Bitdefender",
    "veeam": "Veeam", "acronis": "Acronis", "commvault": "Commvault", "rubrik": "Rubrik",
    "cohesity": "Cohesity", "datto": "Datto", "nakivo": "Nakivo", "altaro": "Altaro", "knowbe4": "KnowBe4",
    "arcserve": "Arcserve", "druva": "Druva", "hornet": "Hornetsecurity", "hornetsecurity": "Hornetsecurity",
    "spamina": "Spamina", "sosafe": "SoSafe", "hoxhunt": "Hoxhunt",
}

# --------------------------------------------------------------------------------------
# Oferta de Hornetsecurity: marcas del propio grupo y competidores directos
# --------------------------------------------------------------------------------------
GROUP_BRANDS = {"Hornetsecurity", "Hornetsecurity (antispameurope)", "Hornetsecurity (marca blanca)",
                "Spamina", "Vade", "Proofpoint", "Proofpoint Essentials", "Proofpoint EFD",
                "EveryCloud", "Zerospam", "Altaro", "IT-Seal"}
EMAIL_COMPETITORS = {"Mimecast", "DMARC Analyzer (Mimecast)", "Barracuda", "Cisco Secure Email",
                     "Broadcom/Symantec Email Security", "Trend Micro", "Sophos", "Forcepoint", "SpamTitan",
                     "N-able Mail Assure", "SpamExperts", "Retarus", "Libraesva", "Trustwave", "FortiMail",
                     "Check Point", "Avanan (Check Point)", "Zix", "Securence", "Abnormal Security",
                     "IRONSCALES", "Egress", "Mailinblack", "ESVA"}
AWARENESS_COMPETITORS = {"KnowBe4", "Cofense", "SoSafe", "Hoxhunt"}
BACKUP_COMPETITORS = {"Veeam", "Acronis", "Commvault", "Rubrik", "Cohesity", "Datto", "Nakivo", "AvePoint",
                      "Keepit", "Druva", "Arcserve"}
DMARC_COMPETITORS = {"dmarcian", "Valimail", "Agari", "Red Sift OnDMARC", "EasyDMARC", "DMARC Analyzer (Mimecast)",
                     "URIports", "PowerDMARC", "Mailhardener", "Sendmarc", "Fraudmarc", "DMARCLY", "Validity"}
COMPETITORS = EMAIL_COMPETITORS | AWARENESS_COMPETITORS | BACKUP_COMPETITORS | DMARC_COMPETITORS
EXTRA_DKIM = ["hse1", "hse2"]  # DKIM de Hornetsecurity: CNAME a hse1/hse2._domainkey.hornetsecurity.com


WEB_FINGERPRINTS = [
    ("wp-content", "WordPress"), ("wp-includes", "WordPress"), ("drupal-settings-json", "Drupal"),
    ("/sites/default/files", "Drupal"), ("/media/jui/", "Joomla"), ("joomla", "Joomla"),
    ("sitecore", "Sitecore"), ("/-/media/", "Sitecore"), ("/etc.clientlibs/", "Adobe AEM"),
    ("/content/dam/", "Adobe AEM"), ("liferay", "Liferay"), ("_layouts/15", "SharePoint"),
    ("__viewstate", "ASP.NET WebForms"), (".aspx", "ASP.NET"), ("umbraco", "Umbraco"),
    ("kentico", "Kentico"), ("dotnetnuke", "DotNetNuke"), ("magento", "Magento"),
    ("prestashop", "PrestaShop"), ("cdn.shopify.com", "Shopify"), ("wixstatic", "Wix"),
    ("squarespace", "Squarespace"), ("js.hs-scripts.com", "HubSpot"), ("webflow", "Webflow"),
    ("googletagmanager.com", "Google Tag Manager"), ("cookielaw.org", "OneTrust"),
    ("onetrust", "OneTrust"), ("cookiebot", "Cookiebot"), ("pardot", "Pardot"),
    ("munchkin", "Marketo"), ("__next_data__", "Next.js"), ("/_next/", "Next.js"),
    ("ng-version", "Angular"), ("clarity.ms", "Microsoft Clarity"), ("zdassets.com", "Zendesk"),
    ("force.com", "Salesforce"),
]

SEC_HEADERS = ["strict-transport-security", "content-security-policy", "x-frame-options",
               "x-content-type-options", "referrer-policy", "permissions-policy"]
KEEP_HEADERS = ["server", "x-powered-by", "x-aspnet-version", "x-aspnetmvc-version", "x-generator",
                "via", "x-cache", "cf-ray", "x-azure-ref", "x-msedge-ref", "x-amz-cf-id", "x-served-by",
                "x-sucuri-id", "x-iinfo", "x-cdn", "x-akamai-transformed", "x-varnish",
                "x-drupal-cache"] + SEC_HEADERS


# --------------------------------------------------------------------------------------
# Utilidades
# --------------------------------------------------------------------------------------

def uniq(it):
    seen, out = set(), []
    for x in it:
        if x and x not in seen:
            seen.add(x)
            out.append(x)
    return out


def match_table(value, table):
    v = (value or "").lower()
    for row in table:
        if row[0].lower() in v:
            return row[1:]
    return None


DOMAIN_RE = re.compile(r"^(?=.{4,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")


def normalize_domain(v):
    d = str(v).strip().lower()
    d = re.sub(r"^[a-z]+://", "", d)
    d = d.split("/")[0].split("?")[0].split(":")[0].strip(".")
    if d.startswith("www."):
        d = d[4:]
    try:
        d = d.encode("idna").decode("ascii")
    except Exception:
        pass
    return d if DOMAIN_RE.match(d) else None
def tokens_of(sub, domain):
    left = sub[: -(len(domain) + 1)] if sub.endswith("." + domain) else sub
    toks = []
    for t in re.split(r"[.\-_]", left):
        t = re.sub(r"\d+$", "", re.sub(r"^\d+", "", t))
        if t:
            toks.append(t)
    return toks


def categorize(sub, domain):
    toks = tokens_of(sub, domain)
    cats = []
    for cat in CATEGORY_PRIORITY:
        words = CATEGORY_TOKENS[cat]
        if any(t in words for t in toks):
            cats.append(cat)
        elif cat in ("acceso_remoto", "seguridad", "microsoft") and any(
                len(w) >= 6 and w in t for t in toks for w in words):
            cats.append(cat)
    vendors = []
    for t in toks:
        for key, name in REMOTE_VENDORS.items():
            if t == key or (len(key) >= 5 and key in t):
                vendors.append(name)
        for key, name in SECURITY_SUB_VENDORS.items():
            if t == key or (len(key) >= 5 and key in t):
                vendors.append(name)
    return cats, uniq(vendors)


# --------------------------------------------------------------------------------------
# DNS
# --------------------------------------------------------------------------------------
class DNS:
    def __init__(self, nameservers=None, port=53, timeout=2.0, lifetime=5.0):
        self.res = dns.resolver.Resolver(configure=not nameservers)
        if nameservers:
            self.res.nameservers = list(nameservers)
            self.res.rotate = True  # repartir la carga entre los resolvedores públicos
        self.res.port = port
        self.res.timeout = timeout
        self.res.lifetime = lifetime
        self.res.cache = dns.resolver.LRUCache(200_000)

    @staticmethod
    def _rd(r, rtype):
        if rtype == "MX":
            return f"{r.preference} {r.exchange.to_text().rstrip('.').lower()}"
        if rtype == "TXT":
            return b"".join(r.strings).decode("utf-8", "replace")
        if rtype == "SRV":
            return f"{r.priority} {r.weight} {r.port} {r.target.to_text().rstrip('.').lower()}"
        if rtype in ("A", "AAAA", "NS", "CNAME", "PTR"):
            return r.to_text().rstrip(".").lower()
        return r.to_text()

    def query(self, name, rtype):
        """Devuelve (estado, valores, nombre_canónico)."""
        try:
            ans = self.res.resolve(name, rtype, raise_on_no_answer=False)
        except dns.resolver.NXDOMAIN:
            return "nxdomain", [], None
        except dns.resolver.NoNameservers:
            return "servfail", [], None
        except dns.exception.Timeout:
            return "timeout", [], None
        except Exception:
            return "error", [], None
        try:
            chain = [rr[0].target.to_text().rstrip(".").lower() for rr in ans.response.answer
                     if rr.rdtype == dns.rdatatype.CNAME]
            canon = " > ".join(uniq(chain)) if chain else ans.canonical_name.to_text().rstrip(".").lower()
        except Exception:
            canon = name
        if ans.rrset is None:
            return "noanswer", [], canon
        return "ok", [self._rd(r, rtype) for r in ans.rrset], canon


_asn_lock = threading.Lock()
_ip_asn: dict = {}
_asn_names: dict = {}


def asn_name(asn, R):
    with _asn_lock:
        if asn in _asn_names:
            return _asn_names[asn]
    st, vals, _ = R.query(f"AS{asn}.asn.cymru.com", "TXT")
    name = ""
    if st == "ok" and vals:
        parts = [p.strip() for p in vals[0].split("|")]
        name = parts[4] if len(parts) > 4 else ""
    with _asn_lock:
        _asn_names[asn] = name
    return name


def asn_for_ip(ip, R):
    if not ip or ":" in ip:
        return None
    with _asn_lock:
        if ip in _ip_asn:
            return _ip_asn[ip]
    rev = ".".join(reversed(ip.split(".")))
    st, vals, _ = R.query(f"{rev}.origin.asn.cymru.com", "TXT")
    info = None
    if st == "ok" and vals:
        parts = [p.strip() for p in vals[0].split("|")]
        if parts and parts[0]:
            asn = parts[0].split()[0]
            name = asn_name(asn, R)
            prov = match_table(name, ASN_MAP) if name else None
            info = {"asn": asn, "nombre": name, "pais": parts[2] if len(parts) > 2 else "",
                    "proveedor": prov[0] if prov else name.split(" - ")[0][:40],
                    "tipo": prov[1] if prov else "otro"}
    with _asn_lock:
        _ip_asn[ip] = info
    return info


def collect_dns(domain, R):
    out = {"estado": None, "apex": {}, "correo": {}, "dkim": {}, "srv": {}, "sondas": {},
           "wildcard": None, "red": {}}
    for t in APEX_TYPES:
        st, v, _ = R.query(domain, t)
        out["apex"][t] = {"status": st, "values": v}
    statuses = [x["status"] for x in out["apex"].values()]
    if "nxdomain" in statuses and not any(s == "ok" for s in statuses):
        out["estado"] = "no_existe"
        return out
    if all(s in ("timeout", "servfail", "error") for s in statuses) or statuses.count("timeout") >= 5:
        out["estado"] = "error_dns"
        out["_retry"] = True
        return out
    out["estado"] = "ok"

    for key, name in (("dmarc", f"_dmarc.{domain}"),):
        st, v, canon = R.query(name, "TXT")
        out["correo"][key] = {"status": st, "values": v,
                              "cname": canon if canon and canon != name else ""}

    for sel in DKIM_SELECTORS:
        name = f"{sel}._domainkey.{domain}"
        st, v, canon = R.query(name, "TXT")
        cn = canon if canon and canon != name else ""
        if st == "ok" or cn:
            out["dkim"][sel] = {"cname": cn, "clave": st == "ok"}

    for s in SRV_NAMES:
        st, v, _ = R.query(f"{s}.{domain}", "SRV")
        if st == "ok":
            out["srv"][s] = v

    rnd = "wc-" + "".join(random.choices(string.ascii_lowercase + string.digits, k=12))
    fq = f"{rnd}.{domain}"
    st, ips, canon = R.query(fq, "A")
    if st == "ok" or (st == "noanswer" and canon and canon != fq):
        out["wildcard"] = {"ips": sorted(ips), "cname": canon if canon and canon != fq else ""}

    consecutive_timeouts = 0
    for lab in PROBES:
        fq = f"{lab}.{domain}"
        st, ips, canon = R.query(fq, "A")
        consecutive_timeouts = consecutive_timeouts + 1 if st == "timeout" else 0
        if consecutive_timeouts >= 5:  # DNS del dominio muy lento: no insistir
            out["sondas_incompletas"] = True
            break
        cn = canon if canon and canon != fq else ""
        if st == "ok" or (st == "noanswer" and cn):
            wc = False
            w = out["wildcard"]
            if w and ((cn and cn == w["cname"]) or (not cn and not w["cname"] and sorted(ips) == w["ips"])):
                wc = True
            p = {"cname": cn, "ips": ips[:4], "wildcard": wc}
            if ips and not wc:
                p["asn"] = asn_for_ip(ips[0], R)
            out["sondas"][lab] = p

    a = out["apex"]["A"]["values"]
    if a:
        out["red"]["apex"] = {"ips": a[:4], "asn": asn_for_ip(a[0], R)}
    mx = sorted((v.split() for v in out["apex"]["MX"]["values"] if len(v.split()) == 2),
                key=lambda x: int(x[0]) if x[0].isdigit() else 99)
    if mx and mx[0][1] not in ("", "."):
        host = mx[0][1]
        st, ips, _ = R.query(host, "A")
        out["red"]["mx"] = {"host": host, "ips": ips[:4], "asn": asn_for_ip(ips[0], R) if ips else None}
    return out


def collect_dns_extra(domain, R):
    """Consultas añadidas después de la primera versión (no hace falta repetir el resto)."""
    out = {"dkim": {}}
    for sel in EXTRA_DKIM:
        name = f"{sel}._domainkey.{domain}"
        st, v, canon = R.query(name, "TXT")
        cn = canon if canon and canon != name else ""
        if st == "timeout":
            out["_retry"] = True
        if st == "ok" or cn:
            out["dkim"][sel] = {"cname": cn, "clave": st == "ok"}
    return out


# --------------------------------------------------------------------------------------
# HTTP
# --------------------------------------------------------------------------------------
_tls = threading.local()


def _session():
    s = getattr(_tls, "s", None)
    if s is None:
        s = requests.Session()
        s.headers.update({"User-Agent": USER_AGENT, "Accept-Language": "es-ES,es;q=0.9,en;q=0.8"})
        ad = requests.adapters.HTTPAdapter(pool_connections=4, pool_maxsize=4, max_retries=0)
        s.mount("https://", ad)
        s.mount("http://", ad)
        _tls.s = s
    return s


def fetch(url, timeout=(6, 15), max_bytes=None):
    """GET sencillo. Devuelve dict con status/url/headers/cookies/text o con 'error'."""
    try:
        resp = _session().get(url, timeout=timeout, allow_redirects=True, stream=True)
    except requests.exceptions.SSLError:
        return {"error": "tls"}
    except requests.exceptions.Timeout:
        return {"error": "timeout"}
    except requests.exceptions.ConnectionError:
        return {"error": "conexion"}
    except Exception as e:
        return {"error": type(e).__name__}
    chunks, n = [], 0
    try:
        for chunk in resp.iter_content(65536):
            chunks.append(chunk)
            n += len(chunk)
            if max_bytes and n >= max_bytes:
                break
    except Exception:
        pass
    finally:
        resp.close()
    cookies = set()
    for r in list(resp.history) + [resp]:
        for c in r.cookies:
            cookies.add(c.name)
    body = b"".join(chunks)
    return {"status": resp.status_code, "url": resp.url,
            "headers": {k.lower(): v for k, v in resp.headers.items()},
            "cookies": sorted(cookies), "text": body.decode(resp.encoding or "utf-8", "replace")}


GUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)


def collect_microsoft(domain):
    out = {}
    retry = False
    r = fetch(f"{MS_LOGIN}/getuserrealm.srf?login=nobody%40{domain}&json=1")
    if r.get("status") == 200:
        try:
            j = json.loads(r["text"])
            out["realm"] = {k: j.get(k) for k in ("NameSpaceType", "FederationBrandName",
                                                   "CloudInstanceName", "AuthURL", "FederationProtocol",
                                                   "DomainName") if j.get(k) not in (None, "")}
        except ValueError:
            out["realm_error"] = "json"
    else:
        out["realm_error"] = r.get("error") or r.get("status")
        retry = True
    r = fetch(f"{MS_LOGIN}/{domain}/.well-known/openid-configuration")
    if r.get("status") == 200:
        try:
            j = json.loads(r["text"])
            m = GUID_RE.search(j.get("token_endpoint", "") + " " + j.get("issuer", ""))
            out["openid"] = {"tenant_id": m.group(0) if m else None,
                             "region": j.get("tenant_region_scope"),
                             "subregion": j.get("tenant_region_sub_scope"),
                             "cloud": j.get("cloud_instance_name")}
        except ValueError:
            out["openid"] = {"tenant_id": None}
    elif r.get("status") in (400, 404):
        out["openid"] = {"tenant_id": None}
    else:
        retry = True
    if retry:
        out["_retry"] = True
    return out


def collect_web(domain):
    tried = []
    for url in (f"https://{domain}/", f"https://www.{domain}/", f"http://{domain}/", f"http://www.{domain}/"):
        r = fetch(url, timeout=(6, 15), max_bytes=400_000)
        tried.append(f"{url} -> {r.get('status') or r.get('error')}")
        if not r.get("status"):
            continue
        h = r["headers"]
        html = r["text"].lower()
        tech = uniq(name for pat, name in WEB_FINGERPRINTS if pat in html)
        gen = re.search(r"<meta[^>]+name=[\"']generator[\"'][^>]+content=[\"']([^\"']+)", r["text"], re.I)
        title = re.search(r"<title[^>]*>(.*?)</title>", r["text"], re.I | re.S)
        server = h.get("server", "")
        powered = h.get("x-powered-by", "")
        if "microsoft-iis" in server.lower():
            tech.insert(0, "IIS (Windows Server)")
        if "asp.net" in powered.lower() or "x-aspnet-version" in h:
            tech.insert(0, "ASP.NET")
        if "php" in powered.lower():
            tech.append("PHP")
        ck = [c.lower() for c in r["cookies"]]
        if "asp.net_sessionid" in ck:
            tech.append("ASP.NET")
        if "phpsessid" in ck:
            tech.append("PHP")
        if "jsessionid" in ck:
            tech.append("Java")
        cdn = []
        if "cf-ray" in h or "cloudflare" in server.lower():
            cdn.append("Cloudflare")
        if "x-azure-ref" in h or "x-msedge-ref" in h:
            cdn.append("Azure Front Door/CDN")
        if "x-amz-cf-id" in h:
            cdn.append("AWS CloudFront")
        if "akamai" in server.lower() or any(k.startswith("x-akamai") for k in h):
            cdn.append("Akamai")
        if "x-sucuri-id" in h:
            cdn.append("Sucuri (WAF)")
        if "x-iinfo" in h or any(c.startswith(("incap_ses", "visid_incap")) for c in ck):
            cdn.append("Imperva (WAF)")
        if "fastly" in (h.get("x-served-by", "") + h.get("via", "")).lower():
            cdn.append("Fastly")
        if "bigip" in server.lower() or any(c.startswith("bigipserver") for c in ck):
            cdn.append("F5 BIG-IP")
        if any(c.startswith("ts01") for c in ck):
            cdn.append("F5 ASM (WAF)")
        if any(c.startswith(("citrix_ns_id", "ns_af", "nsc_")) for c in ck):
            cdn.append("Citrix NetScaler")
        if any("fortiwafsid" in c for c in ck):
            cdn.append("FortiWeb (WAF)")
        if any(c.startswith("barra_counter_session") for c in ck):
            cdn.append("Barracuda WAF")
        return {"estado": "ok", "status": r["status"], "url_final": r["url"],
                "headers": {k: h[k][:300] for k in KEEP_HEADERS if k in h},
                "cookies": r["cookies"][:30], "tecnologias": uniq(tech), "cdn_waf": uniq(cdn),
                "generador": gen.group(1)[:100] if gen else "",
                "titulo": re.sub(r"\s+", " ", title.group(1)).strip()[:150] if title else "",
                "intentos": tried}
    return {"estado": "sin_respuesta", "intentos": tried}


def _issuer_org(issuer):
    m = re.search(r"O=\"?([^,\"]+)", issuer or "")
    return m.group(1).strip() if m else (issuer or "")[:40]


def collect_crtsh(domain, include_expired=False):
    q = f"{CRTSH}/?q=%25.{domain}&output=json&deduplicate=Y" + ("" if include_expired else "&exclude=expired")
    last = None
    for attempt in range(2):
        r = fetch(q, timeout=(10, 90))
        last = r.get("status") or r.get("error")
        if r.get("status") == 200:
            try:
                data = json.loads(r["text"] or "[]")
            except ValueError:
                time.sleep(5 * (attempt + 1))
                continue
            names, issuers = set(), Counter()
            for row in data:
                for n in str(row.get("name_value", "")).split("\n"):
                    n = n.strip().lower().lstrip("*.").rstrip(".")
                    if n and (n == domain or n.endswith("." + domain)) and n != domain:
                        names.add(n)
                issuers[_issuer_org(row.get("issuer_name", ""))] += 1
            subs = sorted(names)
            return {"estado": "ok", "n_certificados": len(data), "n_subdominios": len(subs),
                    "subdominios": subs[:MAX_CRT_SUBS],
                    "emisores": dict(issuers.most_common(6))}
        if r.get("status") in (400, 404):
            return {"estado": f"http_{r['status']}"}
        time.sleep(5 * (attempt + 1))
    return {"estado": f"error ({last})", "_retry": True}


def collect_subs(domain, R, crt):
    subs = (crt or {}).get("subdominios") or []
    probed = {f"{p}.{domain}" for p in PROBES}
    scored = []
    for s in subs:
        if s in probed:
            continue
        cats, _ = categorize(s, domain)
        cats = [c for c in cats if c in CATEGORIAS_UTILES]
        if cats:
            scored.append((min(CATEGORY_PRIORITY.index(c) for c in cats), s))
    scored.sort()
    out = {}
    for _, s in scored[:MAX_RESOLVE_SUBS]:
        st, ips, canon = R.query(s, "A")
        cn = canon if canon and canon != s else ""
        if st == "ok" or cn:
            out[s] = {"cname": cn, "ips": ips[:4], "asn": asn_for_ip(ips[0], R) if ips else None}
        else:
            out[s] = {"no_resuelve": st}
    return out


# --------------------------------------------------------------------------------------
# Señales añadidas en la versión 3
#   - m365_extra: nombre del tenant (xxx.onmicrosoft.com) y si tiene SharePoint / OneDrive
#   - parecidos:  dominios parecidos registrados por otros (imitaciones para phishing)
#   - web_extra:  certificaciones (ISO 27001, ENS...) y ofertas de empleo de su propia web
#   - NIS2 / DORA según el sector (CNAE de SABI)
#   - opcional (--ransomware): víctimas de ransomware publicadas (ransomware.live)
# --------------------------------------------------------------------------------------
SUFIJOS_DOBLES = {"com.es", "org.es", "nom.es", "gob.es", "edu.es", "co.uk", "com.mx", "com.ar", "com.br",
                  "com.pt", "com.co", "com.au", "co.jp"}


def partir_dominio(domain):
    """'acme.com.es' -> ('acme', 'com.es');  'acme.es' -> ('acme', 'es')."""
    parts = domain.split(".")
    if len(parts) >= 3 and ".".join(parts[-2:]) in SUFIJOS_DOBLES:
        return ".".join(parts[:-2]), ".".join(parts[-2:])
    return ".".join(parts[:-1]), parts[-1]

def _tenant_id_de(nombre):
    """Tenant de Microsoft de un dominio (o de xxx.onmicrosoft.com). Devuelve (tenant_id, error_temporal)."""
    r = fetch(f"{MS_LOGIN}/{nombre}/.well-known/openid-configuration")
    if r.get("status") == 200:
        try:
            jj = json.loads(r["text"])
        except ValueError:
            return None, False
        m = GUID_RE.search(jj.get("token_endpoint", "") + " " + jj.get("issuer", ""))
        return (m.group(0).lower() if m else None), False
    if r.get("status") in (400, 404):
        return None, False
    return None, True

TENANT_DKIM_RE = [re.compile(r"_domainkey\.([a-z0-9]+)\.onmicrosoft\.com"),
                  re.compile(r"_domainkey\.([a-z0-9]+)\.[a-z0-9]+-v1\.dkim\.mail\.microsoft")]


def collect_m365_extra(domain, R, dns_data, ms_data):
    """Nombre inicial del tenant (xxx.onmicrosoft.com) tal como la empresa lo publica en sus firmas DKIM, y si
    existen xxx.sharepoint.com (SharePoint) y xxx-my.sharepoint.com (OneDrive). No se prueban nombres al azar."""
    tenant = (((ms_data or {}).get("openid") or {}).get("tenant_id") or "").lower()
    if not tenant:
        return {"estado": "sin_tenant"}
    cands, como = [], {}
    for rec in ((dns_data or {}).get("dkim") or {}).values():
        for rx in TENANT_DKIM_RE:
            mm = rx.search(rec.get("cname", "") or "")
            if mm and mm.group(1) not in cands:
                cands.append(mm.group(1))
                como[mm.group(1)] = "DKIM"
    prefijo, retry = "", False
    for c in cands[:6]:
        tid, err = _tenant_id_de(f"{c}.onmicrosoft.com")
        retry = retry or err
        if tid and tid == tenant:
            prefijo = c
            break
    out = {"estado": "ok", "tenant_prefijo": prefijo, "como": como.get(prefijo, ""), "sharepoint": "", "onedrive": ""}
    if prefijo:
        for clave, host in (("sharepoint", f"{prefijo}.sharepoint.com"), ("onedrive", f"{prefijo}-my.sharepoint.com")):
            st, _, canon = R.query(host, "A")
            if st == "ok" or (canon and canon != host):
                out[clave] = "sí"
            elif st == "nxdomain":
                out[clave] = "no"
            else:
                out["_retry"] = True
    elif retry:
        out["_retry"] = True
    return out
# ---- web: certificaciones y ofertas de empleo (solo páginas de la propia empresa o de su portal de empleo)
MAX_PAGINAS_WEB = 10
ENLACE_CLAVES = {
    "empleo": ("empleo", "trabaja", "trabajar", "careers", "career", "jobs", "job", "unete", "únete", "talento",
               "talent", "vacantes", "vacante", "join", "recruiting", "seleccion", "selección", "work-with-us"),
    "certificaciones": ("certific", "calidad", "quality", "iso", "compliance", "cumplimiento",
                        "seguridad-de-la-informacion", "seguridad-informacion", "politica-de-seguridad", "ens",
                        "acreditaci"),
    "empresa": ("quienes-somos", "quiénes-somos", "sobre-nosotros", "about", "nosotros", "company"),
}
OFERTA_CLAVES = ("oferta", "job", "vacante", "puesto", "position", "posicion", "posición", "apply", "/o/", "opening")
PORTALES_EMPLEO = ("personio.", "teamtailor.com", "workable.com", "greenhouse.io", "lever.co", "smartrecruiters.com",
                   "myworkdayjobs.com", "successfactors", "recruitee.com", "factorialhr.com", "bizneo", "talentclue",
                   "hiringroom", "join.com", "breezy.hr", "softgarden", "jobs.", "careers.", "empleo.", "talento.")
# No se visitan: portales cuyas condiciones prohíben la recogida automática, y redes sociales
NO_SEGUIR = ("linkedin.", "infojobs.", "indeed.", "glassdoor.", "facebook.", "twitter.", "x.com", "instagram.",
             "youtube.", "tiktok.", "trabajos.com", "jobted.", "jooble.")
CERTIFICACIONES = [
    (r"\biso\s*/?\s*(?:iec\s*)?27001", "ISO 27001"),
    (r"esquema nacional de seguridad|certificaci[oó]n ens\b|\bens\s+(?:categor[ií]a\s+)?(?:alta|media|b[aá]sica)\b", "ENS"),
    (r"\biso\s*/?\s*(?:iec\s*)?22301", "ISO 22301"),
    (r"\btisax\b", "TISAX"),
    (r"\bsoc\s?2\b", "SOC 2"),
    (r"\bpci[\s-]?dss\b", "PCI DSS"),
    (r"\biso\s*/?\s*(?:iec\s*)?27701", "ISO 27701"),
    (r"\bnis\s?2\b", "menciona NIS2"),
]
EMPLEO_TEC = [
    (r"\bveeam\b", "Veeam"), (r"\bvmware\b|\bvsphere\b|\besxi\b|\bvcenter\b", "VMware"), (r"\bhyper-?v\b", "Hyper-V"),
    (r"\bnutanix\b", "Nutanix"), (r"\bproxmox\b", "Proxmox"), (r"\bcitrix\b", "Citrix"),
    (r"\bwindows server\b", "Windows Server"),
    (r"\bmicrosoft 365\b|\boffice 365\b|\bo365\b|\bm365\b", "Microsoft 365"), (r"\bsharepoint\b", "SharePoint"),
    (r"\bonedrive\b", "OneDrive"), (r"\bmicrosoft teams\b", "Teams"),
    (r"\bexchange (?:online|server)\b|\bmicrosoft exchange\b", "Exchange"), (r"\bintune\b", "Intune"),
    (r"\bactive directory\b|\bdirectorio activo\b|\bentra id\b|\bazure ad\b", "Active Directory / Entra ID"),
    (r"\bazure\b", "Azure"), (r"\bgoogle workspace\b|\bg suite\b", "Google Workspace"),
    (r"\baws\b|\bamazon web services\b", "AWS"),
    (r"\bacronis\b", "Acronis"), (r"\bcommvault\b", "Commvault"), (r"\bveritas\b|\bbackup exec\b|\bnetbackup\b", "Veritas"),
    (r"\brubrik\b", "Rubrik"), (r"\bcohesity\b", "Cohesity"), (r"\bsynology\b|\bqnap\b", "NAS (Synology/QNAP)"),
    (r"\bfortinet\b|\bfortigate\b", "Fortinet"), (r"\bsophos\b", "Sophos"), (r"\bpalo alto\b", "Palo Alto"),
    (r"\bcrowdstrike\b", "CrowdStrike"), (r"\bsentinelone\b", "SentinelOne"),
    (r"microsoft defender|defender for (?:endpoint|office)", "Microsoft Defender"),
    (r"\bknowbe4\b", "KnowBe4"), (r"\bmimecast\b", "Mimecast"), (r"\bproofpoint\b", "Proofpoint"),
    (r"\bmacos\b|\bmac os\b|\bjamf\b", "macOS / Jamf"),
]
EMPLEO_PUESTOS = [
    (r"t[eé]cnic[oa] de sistemas|administrador(?:a)? de sistemas|\bsysadmin\b|system administrator|ingenier[oa] de sistemas", "sistemas"),
    (r"ciberseguridad|cybersecurity|seguridad inform[aá]tica|\bciso\b|security analyst|analista de seguridad", "ciberseguridad"),
    (r"help ?desk|service desk|soporte (?:it|inform[aá]tico|t[eé]cnico)|t[eé]cnic[oa] (?:it|inform[aá]tico)|microinform[aá]tica", "soporte IT"),
    (r"responsable de (?:it|sistemas|inform[aá]tica|tecnolog[ií]a)|director(?:a)? de (?:sistemas|tecnolog[ií]a|it)\b|\bit manager\b", "dirección IT"),
]
LINK_RE = re.compile(r"""<a\s[^>]*?href\s*=\s*["']([^"'#]+)["'][^>]*>(.*?)</a>""", re.I | re.S)
_robots_lock = threading.Lock()
_robots: dict = {}


def _texto(html):
    html = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", html or "")
    return re.sub(r"\s+", " ", unescape(re.sub(r"(?s)<[^>]+>", " ", html))).lower()


def _enlaces(html, base):
    out = []
    for href, txt in LINK_RE.findall(html or ""):
        url = urljoin(base, unescape(href.strip())).split("#")[0]
        if url.startswith(("http://", "https://")):
            out.append((url, _texto(txt)[:120]))
    return out


def _host(url):
    return urlparse(url).netloc.lower().split(":")[0]


def _registrable(host):
    base, suf = partir_dominio(host)
    return f"{base.split('.')[-1]}.{suf}" if base else host


def _clases_enlace(url, txt):
    p = urlparse(url)
    s = f"{p.netloc} {p.path} {txt}".lower()
    toks = set(re.findall(r"[a-zñáéíóúü0-9]+", s))
    return [c for c, claves in ENLACE_CLAVES.items()
            if any((k in toks) if len(k) <= 4 else (k in s) for k in claves)]


def _robots_permite(url):
    p = urlparse(url)
    key = f"{p.scheme}://{p.netloc}"
    with _robots_lock:
        rp = _robots.get(key, "pendiente")
    if rp == "pendiente":
        r = fetch(key + "/robots.txt", timeout=(5, 10), max_bytes=200_000)
        rp = None
        if r.get("status") == 200 and r.get("text"):
            rp = urllib.robotparser.RobotFileParser()
            rp.parse(r["text"].splitlines())
        with _robots_lock:
            _robots[key] = rp
    return rp is None or rp.can_fetch("*", url)


def collect_web_extra(domain, W):
    """Lee unas pocas páginas de la web de la empresa (máx. 10, respetando robots.txt): certificaciones
    y ofertas de empleo (tecnologías y puestos de informática que piden)."""
    if (W or {}).get("estado") != "ok":
        return {"estado": "sin_web"}
    inicio = W.get("url_final") or f"https://{domain}/"
    hosts = {domain, _registrable(_host(inicio))}
    visitadas, bloqueadas = [], [0]
    textos = {"inicio": [], "empleo": [], "certificaciones": [], "empresa": []}

    def mismo_sitio(u):
        h = _host(u)
        return any(h == x or h.endswith("." + x) for x in hosts)

    def portal(u):
        h = _host(u)
        return any(a in h for a in PORTALES_EMPLEO)

    def prohibido(u):
        return any(b in _host(u) for b in NO_SEGUIR)

    def get(u):
        if len(visitadas) >= MAX_PAGINAS_WEB or u in visitadas or prohibido(u):
            return None
        if not _robots_permite(u):
            bloqueadas[0] += 1
            return None
        if visitadas:
            time.sleep(0.5)  # sin prisas: una página cada medio segundo como mucho
        visitadas.append(u)
        r = fetch(u, timeout=(6, 15), max_bytes=600_000)
        if r.get("status") != 200 or "html" not in (r.get("headers") or {}).get("content-type", "text/html"):
            return None
        return r

    r = get(inicio)
    if not r:
        return {"estado": "sin_respuesta", "paginas": visitadas, "bloqueadas_robots": bloqueadas[0]}
    textos["inicio"].append((r["url"], _texto(r["text"])))
    hosts.add(_registrable(_host(r["url"])))
    elegidos = {"empleo": [], "certificaciones": [], "empresa": []}
    limite = {"empleo": 2, "certificaciones": 2, "empresa": 1}
    for u, t in _enlaces(r["text"], r["url"]):
        if prohibido(u):
            continue
        for c in _clases_enlace(u, t):
            if not (mismo_sitio(u) or (c == "empleo" and portal(u))):
                continue
            if len(elegidos[c]) < limite[c] and u not in elegidos[c]:
                elegidos[c].append(u)
                break
    n_ofertas = 0
    for c in ("empleo", "certificaciones", "empresa"):
        for u in elegidos[c]:
            rr = get(u)
            if not rr:
                continue
            textos[c].append((rr["url"], _texto(rr["text"])))
            if c != "empleo":
                continue
            ofertas = uniq(x for x, t in _enlaces(rr["text"], rr["url"])
                           if x not in elegidos["empleo"] and (mismo_sitio(x) or portal(x)) and not prohibido(x)
                           and any(k in (urlparse(x).path + " " + t).lower() for k in OFERTA_CLAVES))
            n_ofertas = max(n_ofertas, len(ofertas))
            for x in ofertas[:4]:
                r2 = get(x)
                if r2:
                    textos["empleo"].append((r2["url"], _texto(r2["text"])))
    certs, cert_url = [], ""
    for c in ("certificaciones", "inicio", "empresa", "empleo"):
        for u, t in textos[c]:
            for rx, name in CERTIFICACIONES:
                if name not in certs and re.search(rx, t):
                    certs.append(name)
                    cert_url = cert_url or u
    emp = " ".join(t for _, t in textos["empleo"])
    return {"estado": "ok", "paginas": visitadas, "bloqueadas_robots": bloqueadas[0],
            "empleo_url": textos["empleo"][0][0] if textos["empleo"] else "",
            "n_ofertas": n_ofertas,
            "empleo_tecnologias": [n for rx, n in EMPLEO_TEC if re.search(rx, emp)],
            "empleo_puestos_it": [n for rx, n in EMPLEO_PUESTOS if re.search(rx, emp)],
            "empleo_backup": bool(re.search(r"copias? de seguridad|\bbackups?\b|\brespaldos?\b", emp)),
            "certificaciones": certs, "certificaciones_url": cert_url}

# ---- NIS2 y DORA según el sector (CNAE 2009 de SABI). Aproximación: la ley española aún está en trámite.
NIS2_SECTORES = [
    (("351", "352", "353"), "Energía", "I"),
    (("0610", "0620", "1920", "4950"), "Energía (petróleo y gas)", "I"),
    (("4910", "4920"), "Transporte ferroviario", "I"),
    (("5010", "5020", "5030", "5040", "5222"), "Transporte marítimo y puertos", "I"),
    (("5110", "5121", "5223"), "Transporte aéreo y aeropuertos", "I"),
    (("5221",), "Transporte por carretera (infraestructuras)", "I"),
    (("6419",), "Banca", "I"),
    (("6611",), "Infraestructuras de los mercados financieros", "I"),
    (("861", "862", "869"), "Sanidad", "I"),
    (("21",), "Sanidad (fabricación farmacéutica)", "I"),
    (("7211",), "Sanidad (I+D de medicamentos)", "I"),
    (("3600",), "Agua potable", "I"),
    (("3700",), "Aguas residuales", "I"),
    (("61",), "Infraestructura digital (telecomunicaciones)", "I"),
    (("6311",), "Infraestructura digital (centros de datos y nube)", "I"),
    (("6202", "6203", "6209"), "Gestión de servicios TIC", "I"),
    (("531", "532"), "Servicios postales y de mensajería", "II"),
    (("38", "39"), "Gestión de residuos", "II"),
    (("20", "4675"), "Sustancias químicas", "II"),
    (("10", "11", "463"), "Alimentación (producción, transformación y distribución mayorista)", "II"),
    (("3250", "266"), "Fabricación de productos sanitarios", "II"),
    (("26",), "Fabricación de productos informáticos, electrónicos y ópticos", "II"),
    (("27",), "Fabricación de material eléctrico", "II"),
    (("28",), "Fabricación de maquinaria", "II"),
    (("29",), "Fabricación de vehículos de motor", "II"),
    (("30",), "Fabricación de otro material de transporte", "II"),
    (("6312",), "Proveedores digitales", "II"),
    (("72",), "Investigación", "II"),
]
_NIS2_PREFIJOS = sorted(((p, s, a) for ps, s, a in NIS2_SECTORES for p in ps), key=lambda x: -len(x[0]))


def clasificar_nis2(cnae, empleados=None, facturacion_miles=None):
    """Devuelve (nis2, nis2_sector, dora). nis2: esencial / importante / no / '' (sin CNAE)."""
    c = str(cnae or "").strip()
    if not c.isdigit():
        return "", "", ""
    c = c.zfill(4)
    dora = "sí" if (c[:2] in ("64", "65", "66") and not c.startswith("6420")) else "no"
    hit = next(((s, a) for p, s, a in _NIS2_PREFIJOS if c.startswith(p)), None)
    if not hit:
        return "no", "", dora
    try:
        emp = float(empleados) if empleados not in (None, "") else None
    except (TypeError, ValueError):
        emp = None
    try:
        fac = float(facturacion_miles) if facturacion_miles not in (None, "") else None
    except (TypeError, ValueError):
        fac = None
    if (emp or 0) >= 250 or (fac or 0) >= 50_000:
        tam = "grande"
    elif (emp or 0) >= 50 or (fac or 0) >= 10_000 or (emp is None and fac is None):
        tam = "mediana"
    else:
        return "no (empresa pequeña)", f"{hit[0]} (anexo {hit[1]})", dora
    nivel = "esencial" if (hit[1] == "I" and tam == "grande") else "importante"
    return nivel, f"{hit[0]} (anexo {hit[1]})", dora

class Cache:
    def __init__(self, root):
        self.root = Path(root)

    def _p(self, stage, domain):
        return self.root / stage / f"{domain}.json"

    def get(self, stage, domain):
        p = self._p(stage, domain)
        if p.exists():
            try:
                return json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                return None
        return None

    def put(self, stage, domain, data):
        p = self._p(stage, domain)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, p)


def run_stage(name, domains, func, workers, cache, refresh=False):
    results = {}
    todo = []
    for d in domains:
        c = None if refresh else cache.get(name, d)
        if c is None:
            todo.append(d)
        else:
            results[d] = c
    print(f"\n[{name}] {len(domains)} dominios: {len(results)} ya en caché, {len(todo)} pendientes")
    if not todo:
        return results

    def safe(d):
        try:
            return func(d)
        except Exception as e:  # pragma: no cover
            return {"_retry": True, "_error": f"{type(e).__name__}: {e}"[:300]}

    t0, last = time.time(), 0.0
    ex = ThreadPoolExecutor(max_workers=workers)
    try:
        futs = {ex.submit(safe, d): d for d in todo}
        for i, f in enumerate(as_completed(futs), 1):
            d = futs[f]
            res = f.result()
            results[d] = res
            if not res.get("_retry"):
                cache.put(name, d, res)
            now = time.time()
            if now - last > 2 or i == len(todo):
                last = now
                el = now - t0
                eta = el / i * (len(todo) - i)
                sys.stdout.write(f"\r  {i}/{len(todo)} ({100 * i // len(todo)} %)  "
                                 f"transcurrido {el / 60:.1f} min, quedan ~{eta / 60:.1f} min   ")
                sys.stdout.flush()
        print()
    except KeyboardInterrupt:
        ex.shutdown(wait=False, cancel_futures=True)
        raise
    ex.shutdown(wait=True)
    retry = sum(1 for d in todo if results.get(d, {}).get("_retry"))
    if retry:
        print(f"  {retry} dominios con errores temporales: se reintentarán si vuelves a lanzar el script.")
    return results


# --------------------------------------------------------------------------------------
# Interpretación
# --------------------------------------------------------------------------------------
def j(xs, n=None):
    xs = [str(x) for x in xs if x not in (None, "")]
    if n and len(xs) > n:
        xs = xs[:n] + [f"(+{len(xs) - n})"]
    return "; ".join(xs)


def parse_kv(rec):
    out = {}
    for part in rec.split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip().lower()] = v.strip()
    return out
def analyze(domain, st):
    D, M, W = st.get("dns") or {}, st.get("microsoft") or {}, st.get("web") or {}
    C, S = st.get("crtsh") or {}, st.get("subs") or {}
    E = st.get("dns_extra") or {}
    E2, WX = st.get("m365_extra") or {}, st.get("web_extra") or {}
    if E2.get("como") not in ("DKIM", None):  # solo el nombre de tenant que publica la propia empresa
        E2 = {}
    row = {"dominio": domain, "estado_dns": D.get("estado") or "sin datos"}
    if D.get("estado") != "ok":
        if D.get("estado") == "error_dns":
            row["errores"] = "el DNS del dominio no responde (se reintentará al relanzar)"
        return row

    apex = D.get("apex", {})

    def vals(t):
        return (apex.get(t) or {}).get("values", [])

    txts = vals("TXT")
    secvend, saas, mkt = [], [], []

    # ---- correo
    mx = []
    for v in vals("MX"):
        parts = v.split()
        if len(parts) == 2 and parts[1] not in ("", "."):
            mx.append((int(parts[0]) if parts[0].isdigit() else 99, parts[1]))
    mx_hosts = [h for _, h in sorted(mx)]
    mx_m = [(h, match_table(h, MX_PROVIDERS)) for h in mx_hosts]
    gateways = uniq(m[0] for _, m in mx_m if m and m[1] == "gateway")
    mx_plat = uniq(m[0] for _, m in mx_m if m and m[1] != "gateway")
    secvend += gateways

    spf = [t for t in txts if t.lower().startswith("v=spf1")]
    spf_l = spf[0].lower() if spf else ""
    spf_inc = re.findall(r"(?:include:|redirect=)(\S+)", spf_l)
    if not spf:
        spf_pol = "sin SPF"
    elif len(spf) > 1:
        spf_pol = "varios SPF (inválido)"
    else:
        m = re.search(r"(?:^|\s)([+\-~?]?)all(?:\s|$)", spf_l)
        spf_pol = ({"-": "-all", "~": "~all", "?": "?all", "+": "+all", "": "+all"}[m.group(1)]
                   if m else ("redirect" if "redirect=" in spf_l else "sin 'all'"))
    spf_srv = []
    for inc in spf_inc:
        mm = match_table(inc, SPF_INCLUDES)
        if mm:
            spf_srv.append(mm[0])
            (secvend if mm[1] == "seguridad" else mkt if mm[1] == "marketing" else saas).append(mm[0])

    dm = [v for v in (D.get("correo", {}).get("dmarc", {}).get("values", []))
          if v.lower().startswith("v=dmarc1")]
    dmarc_tags = parse_kv(dm[0]) if dm else {}
    dmarc_p = dmarc_tags.get("p", "").lower() if dm else "sin DMARC"
    rua_doms = re.findall(r"@([a-z0-9.\-]+)", (dmarc_tags.get("rua", "") + dmarc_tags.get("ruf", "")).lower())
    dmarc_vend = uniq(m[0] for m in (match_table(x, DMARC_VENDORS) for x in rua_doms) if m)
    secvend += dmarc_vend

    # ---- tokens TXT
    txt_srv, other_tokens = [], []
    for t in txts:
        tl = t.lower().strip()
        if tl.startswith(("v=spf1", "v=dmarc1")):
            continue
        m = re.match(r"^([a-z0-9_.\-]+)\s*[=:]", tl)
        if not m:
            continue
        name = m.group(1)
        hit = None
        for key, svc, kind in TXT_TOKENS:
            if name == key or (len(key) >= 4 and name.startswith(key)) or (len(key) >= 5 and key in name):
                hit = (svc, kind)
                break
        if hit:
            txt_srv.append(hit)
            {"seguridad": secvend, "identidad": secvend, "marketing": mkt}.get(hit[1], saas).append(hit[0])
        else:
            other_tokens.append(name)

    # ---- sondas
    P = {k: v for k, v in (D.get("sondas") or {}).items() if not v.get("wildcard")}

    def cn(lab):
        return (P.get(lab) or {}).get("cname", "")

    srv = D.get("srv") or {}

    def ms_target(lab, patterns):
        """El subdominio apunta a Microsoft: por el CNAME (cadena o nombre final) o por la red (ASN)."""
        p = P.get(lab)
        if not p:
            return False
        c = p.get("cname", "")
        return any(x in c for x in patterns) or (p.get("asn") or {}).get("proveedor") == "Microsoft/Azure"

    realm = M.get("realm") or {}
    ns_type = realm.get("NameSpaceType", "")
    authurl = realm.get("AuthURL", "") or ""
    idp_host = (urlparse(authurl).hostname or "").lower()
    idp = ""
    if ns_type == "Federated":
        al = authurl.lower()
        if "/adfs/" in al or idp_host.startswith(("adfs", "sts", "fs.", "fs1", "sso")):
            idp = "ADFS"
        elif "okta" in al:
            idp = "Okta"
        elif "ping" in al:
            idp = "Ping Identity"
        elif "onelogin" in al:
            idp = "OneLogin"
        elif "duosecurity" in al:
            idp = "Cisco Duo"
        elif "google" in al:
            idp = "Google"
        elif "citrix" in al:
            idp = "Citrix"
        else:
            idp = idp_host or "otro"
        if idp in ("Okta", "Ping Identity", "OneLogin", "Cisco Duo"):
            secvend.append(idp)
    tenant = (M.get("openid") or {}).get("tenant_id")

    dkim = {**(D.get("dkim") or {}), **(E.get("dkim") or {})}
    if any("hornetsecurity" in (dkim.get(sel) or {}).get("cname", "") for sel in EXTRA_DKIM):
        secvend.append("Hornetsecurity")  # firma DKIM delegada en Hornetsecurity
    sig = {
        "mx_m365": any(m and m[0] == "Microsoft 365" for _, m in mx_m),
        "mx_google": any(m and m[0] == "Google Workspace" for _, m in mx_m),
        "txt_ms": any(s == "Microsoft 365" for s, _ in txt_srv),
        "spf_ms": "Microsoft 365" in spf_srv,
        "spf_google": "Google Workspace" in spf_srv,
        "dkim_ms": any("onmicrosoft.com" in (dkim.get(s) or {}).get("cname", "") for s in ("selector1", "selector2")),
        "dkim_google": "google" in dkim,
        "intune": ms_target("enterpriseenrollment", ("manage.microsoft.com", "cloudapp.azure.com", "msedge.net"))
                  and "awmdm.com" not in cn("enterpriseenrollment"),
        "entra_reg": ms_target("enterpriseregistration", ("enterpriseregistration.windows.net", ".aadg.")),
        "msoid": ms_target("msoid", ("microsoftonline", ".aadg.")),
        "teams": ms_target("lyncdiscover", ("lync.com", "msedge.net")) or "lync.com" in cn("sip")
                 or any("lync.com" in v for v in srv.get("_sipfederationtls._tcp", [])),
        "skype_onprem": bool(P.get("lyncdiscover")) and not ms_target("lyncdiscover", ("lync.com", "msedge.net")),
        "idp": idp,
    }
    sig["ms_tenant"] = bool(sig["mx_m365"] or sig["txt_ms"] or sig["spf_ms"] or sig["dkim_ms"] or tenant
                            or sig["intune"] or sig["entra_reg"] or sig["msoid"]
                            or ns_type in ("Managed", "Federated"))
    sig["google_mail"] = sig["mx_google"] or (sig["spf_google"] and not sig["mx_m365"])

    # Exchange propio
    # Solo cuenta si el servicio está en una red propia (operador, centro de datos u otra), no en la nube
    # de Microsoft ni en un hosting (Exchange alojado por un proveedor no es "propio").
    MS_HINTS = ("outlook", "office", "microsoft", "msedge", "lync.com")

    def own_network(p):
        return bool(p and p.get("ips") and not any(h in p.get("cname", "") for h in MS_HINTS)
                    and (p.get("asn") or {}).get("tipo") not in ("cloud", "cdn_waf", "hosting", "saas"))

    exch = []
    if own_network(P.get("autodiscover")):
        exch.append("autodiscover propio")
    for lab in ("owa", "exchange"):
        if own_network(P.get(lab)):
            exch.append(f"{lab}.{domain}")
    for v in srv.get("_autodiscover._tcp", []):
        target = v.split()[-1] if v.split() else ""
        if target.endswith("." + domain) and own_network(P.get(target[: -(len(domain) + 1)])):
            exch.append("SRV autodiscover propio")

    # ---- subdominios (sondas + crt.sh)
    allsubs = {}
    for lab, p in P.items():
        allsubs[f"{lab}.{domain}"] = {"fuente": "sonda DNS", **p}
    for s in (C.get("subdominios") or []):
        allsubs.setdefault(s, {"fuente": "crt.sh"})
        if s in S:
            allsubs[s].update({k: v for k, v in S[s].items()})
    remote_subs, remote_vend, ms_subs, idn_subs, infra_subs = [], [], [], [], []
    for s, p in allsubs.items():
        cats, vend = categorize(s, domain)
        svc = match_table(p.get("cname", ""), SERVICE_CNAMES)
        lab = s[: -(len(domain) + 1)] if p["fuente"] == "sonda DNS" else ""
        if lab == "enterpriseenrollment" and sig["intune"]:
            svc = ("Intune", "microsoft")
        elif lab == "enterpriseregistration" and sig["entra_reg"]:
            svc = ("Entra ID (registro de dispositivos)", "microsoft")
        elif lab == "msoid" and sig["msoid"]:
            svc = ("Microsoft Entra ID", "microsoft")
        elif lab == "lyncdiscover" and sig["teams"]:
            svc = ("Teams / Skype Online", "microsoft")
        if svc:
            if svc[1] == "seguridad" or svc[1] == "identidad":
                secvend.append(svc[0])
            elif svc[1] == "saas":
                saas.append(svc[0])
        if "acceso_remoto" in cats and not svc:
            remote_subs.append(s)
            remote_vend += [v for v in vend if v in REMOTE_VENDORS.values()]
        if "microsoft" in cats:
            ms_subs.append(s)
            toks = tokens_of(s, domain)
            if p["fuente"] == "crt.sh" and toks and toks[0] in ("owa", "exchange", "mapi", "ews", "activesync") \
                    and (not p.get("ips") or own_network(p)):
                exch.append(s)
        if "identidad" in cats:
            idn_subs.append(s)
        if "infra_expuesta" in cats:
            infra_subs.append(s)
        if "seguridad" in cats:
            secvend += [v for v in vend if v in SECURITY_SUB_VENDORS.values()]
    exch = uniq(exch)
    remote_vend = uniq(remote_vend)

    W_tech = W.get("tecnologias", [])
    sig["exch_onprem"] = exch
    sig["iis"] = any(t in ("IIS (Windows Server)", "ASP.NET", "ASP.NET WebForms") for t in W_tech)
    sig["citrix_rds"] = any(("Citrix" in v or "RDS" in v) for v in remote_vend) or \
        any(k == "citrix" for _, k in txt_srv)
    sig["apple"] = any(k == "apple" for _, k in txt_srv)

    # ---- plataforma de correo
    if sig["mx_m365"]:
        plat = "Microsoft 365"
    elif sig["mx_google"]:
        plat = "Google Workspace"
    elif gateways and sig["spf_ms"]:
        plat = "Microsoft 365 (tras gateway)"
    elif gateways and sig["spf_google"]:
        plat = "Google Workspace (tras gateway)"
    elif mx_plat:
        plat = mx_plat[0]
    elif exch:
        plat = "Exchange propio (probable)"
    elif mx_hosts and all(h.endswith("." + domain) or h == domain for h in mx_hosts):
        plat = "servidor propio"
    elif gateways:
        plat = "desconocida (tras gateway)"
    elif not mx_hosts:
        plat = "sin MX"
    else:
        plat = f"otro: {mx_hosts[0]}"

    # ---- red, DNS, web
    ns = vals("NS")
    ns_prov = uniq((match_table(h, [(k, v) for k, v in NS_PROVIDERS]) or
                    (("propio",) if h.endswith("." + domain) else (h.split(".", 1)[-1],)))[0] for h in ns)

    hdr = W.get("headers") or {}
    sec_present = [h for h in SEC_HEADERS if h in hdr]
    cdn = list(W.get("cdn_waf") or [])
    www_cn = match_table(cn("www"), SERVICE_CNAMES)
    if www_cn and www_cn[1] in ("cdn_waf", "seguridad"):
        cdn.append(www_cn[0])
    web_asn = (D.get("red") or {}).get("apex", {}).get("asn") or (P.get("www") or {}).get("asn") or {}
    if web_asn.get("tipo") == "cdn_waf":
        cdn.append(web_asn.get("proveedor"))
    cdn = uniq(cdn)
    secvend += [c for c in cdn if any(w in c for w in ("WAF", "Imperva", "Sucuri", "F5", "FortiWeb", "Barracuda"))]

    # ---- marcas del grupo y competencia visibles
    allvend = uniq(secvend)
    grupo = [v for v in allvend if v in GROUP_BRANDS]
    competencia = [v for v in allvend if v in COMPETITORS]
    google = sig["mx_google"] or sig["spf_google"] or sig["dkim_google"]
    row.update({
        # correo
        "correo_plataforma": plat,
        "correo_filtro": j(gateways) or "ninguno visible",
        "cliente_grupo_hornetsecurity": j(grupo),
        "competencia": j(competencia),
        "mx": j(mx_hosts, 3),
        "spf": spf_pol,
        "spf_servicios": j(uniq(spf_srv)),
        "dmarc": dmarc_p,
        "dmarc_herramienta": j(dmarc_vend),
        # Microsoft y puesto de trabajo
        "microsoft_365": "sí" if sig["ms_tenant"] else "no",
        "ms_nombre_tenant": realm.get("FederationBrandName", ""),
        "ms_inicio_sesion": ns_type if ns_type in ("Managed", "Federated") else "",
        "ms_proveedor_identidad": idp,
        "intune": "sí" if sig["intune"] else "no",
        "entra_registro_dispositivos": "sí" if sig["entra_reg"] else "no",
        "teams": "sí" if sig["teams"] else "no",
        "skype_propio": "sí" if sig["skype_onprem"] else "no",
        "exchange_propio": j(exch, 5),
        "sharepoint": E2.get("sharepoint", ""),
        "onedrive": E2.get("onedrive", ""),
        "google_workspace": "sí" if google else "no",
        "gestion_apple": "sí" if sig["apple"] else "no",
        # servidores y exposición
        "acceso_remoto": j(remote_subs, 8),
        "acceso_remoto_tecnologia": j(remote_vend),
        "inicio_sesion_propio": j(idn_subs, 6),
        "servidores_publicados": j(infra_subs, 6),
        "n_subdominios_certificados": C.get("n_subdominios", "") if C.get("estado") == "ok" else "",
        "emisores_certificados": j(list((C.get("emisores") or {}).keys())[:4]),
        "dns_proveedor": j(ns_prov),
        "saas": j(uniq(saas)),
        # web oficial
        "web": W.get("url_final", ""),
        "web_responde": ("sí" if W.get("estado") == "ok" else "no") if W else "",
        "web_tecnologias": j(W_tech + ([W["generador"]] if W.get("generador") else [])),
        "web_proteccion_cdn_waf": j(cdn),
        "web_cabeceras_seguridad": j(sec_present),
        "certificaciones": j(WX.get("certificaciones") or []),
        "certificaciones_url": WX.get("certificaciones_url", ""),
        "empleo_url": WX.get("empleo_url", ""),
        "empleo_ofertas": WX.get("n_ofertas", "") if WX.get("estado") == "ok" else "",
        "empleo_tecnologias": j(WX.get("empleo_tecnologias") or []),
        "empleo_puestos_it": j(WX.get("empleo_puestos_it") or []),
        "empleo_menciona_backup": (("sí" if WX.get("empleo_backup") else "no")
                                   if WX.get("estado") == "ok" and WX.get("empleo_url") else ""),
        "errores": j(["sondas DNS incompletas (DNS lento)" if D.get("sondas_incompletas") else "",
                      f"microsoft: {M['realm_error']}" if M.get("realm_error") else "",
                      f"crt.sh: {C.get('estado')}" if C and C.get("estado") != "ok" else "",
                      f"web: {W.get('estado')}" if W and W.get("estado") != "ok" else ""]),
    })
    return row


def _clean(df):
    try:
        from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    except Exception:  # pragma: no cover
        ILLEGAL_CHARACTERS_RE = re.compile(r"[\000-\010]|[\013-\014]|[\016-\037]")

    def f(v):
        if isinstance(v, str):
            v = ILLEGAL_CHARACTERS_RE.sub("", v)
            return v[:32000]
        return v
    return df.map(f) if hasattr(df, "map") else df.applymap(f)


CNAE_SECTIONS = [((1, 3), "Agricultura, ganadería y pesca"), ((5, 9), "Industrias extractivas"),
                 ((10, 33), "Industria manufacturera"), ((35, 35), "Energía"), ((36, 39), "Agua y residuos"),
                 ((41, 43), "Construcción"), ((45, 47), "Comercio"), ((49, 53), "Transporte y logística"),
                 ((55, 56), "Hostelería"), ((58, 63), "Información y comunicaciones"),
                 ((64, 66), "Finanzas y seguros"), ((68, 68), "Inmobiliario"),
                 ((69, 75), "Actividades profesionales y técnicas"), ((77, 82), "Servicios administrativos"),
                 ((84, 84), "Administración pública"), ((85, 85), "Educación"),
                 ((86, 88), "Sanidad y servicios sociales"), ((90, 93), "Ocio y cultura"),
                 ((94, 96), "Otros servicios"), ((97, 99), "Otros")]
INDEPENDENCIA = {"A": "independiente (ningún accionista con más del 25 %)",
                 "B": "sin dueño mayoritario (algún accionista con 25-50 %)",
                 "C": "controlada indirectamente por otra empresa (más del 50 %)",
                 "D": "filial (otra empresa tiene más del 50 %)",
                 "U": "desconocido"}


def _excel_date(v):
    try:
        f = float(v)
        return pd.Timestamp("1899-12-30") + pd.Timedelta(days=f) if f > 0 else None
    except (TypeError, ValueError):
        try:
            return pd.to_datetime(v, dayfirst=True)
        except Exception:
            return None


def load_sabi(path):
    """Lee la exportación de SABI (hoja Resultados) y la indexa por dominio web."""
    df = pd.read_excel(path, sheet_name="Resultados")
    df = df.drop(columns=[c for c in df.columns if str(c).startswith("Unnamed")])
    df.columns = [re.sub(r"\s+", " ", str(c)).strip() for c in df.columns]

    def col(*keys):
        for c in df.columns:
            if all(k.lower() in c.lower() for k in keys):
                return c
        return None

    C = {"nombre": col("Nombre"), "nif": col("NIF"), "localidad": col("Localidad"),
         "consolidacion": col("consolidación"), "ultimo_ano": col("Ultimo año"),
         "ingresos": col("Ingresos de explotación"), "provincia": col("Provincia"),
         "comunidad": col("Comunidad"), "web": col("web"), "estado": col("Estado"),
         "cnae": col("Código primario CNAE"), "cnae_txt": col("Literal", "CNAE"),
         "empleados": col("empleados"), "guo": col("GUO", "Nombre"), "guo_pais": col("GUO", "País"),
         "indep": col("Independencia"), "constitucion": col("constitución"), "forma": col("Forma jurídica")}
    out = {}
    for _, r in df.iterrows():
        estado = str(r.get(C["estado"]) or "") if C["estado"] else ""
        if estado and not estado.lower().startswith("activa"):
            continue  # solo empresas activas
        d = normalize_domain(r.get(C["web"])) if isinstance(r.get(C["web"]), str) else None
        if not d:
            continue
        rec = {k: (None if (C[k] is None or pd.isna(r.get(C[k]))) else r.get(C[k])) for k in C}
        if d in out:
            out[d]["_otras"].append(str(rec["nombre"]))
        else:
            rec["_otras"] = []
            out[d] = rec
    return out


def cargar_sabis(patrones):
    """Una o varias exportaciones de SABI (se admiten comodines: SABI_Export_*.xlsx). Devuelve
    ({dominio: datos de la empresa}, [archivos leídos]). Si un dominio sale en varias, se queda la primera."""
    import glob
    archivos = []
    for p in patrones:
        encontrados = sorted(glob.glob(p)) or ([p] if Path(p).exists() else [])
        if not encontrados:
            sys.exit(f"No encuentro la exportación de SABI: {p}")
        archivos += [f for f in encontrados if not Path(f).name.startswith("~$") and f not in archivos]
    sabi = {}
    for f in archivos:
        for d, rec in load_sabi(f).items():
            if d in sabi:
                sabi[d]["_otras"] += [str(rec["nombre"])] + rec["_otras"]
            else:
                sabi[d] = rec
    print(f"SABI: {len(archivos)} exportación(es), {len(sabi)} dominios web de empresas activas")
    return sabi, archivos


def apply_sabi(rows, sabi):
    """Añade a cada fila los datos de SABI de su dominio (o de un subdominio suyo)."""
    by_parent = {}
    for d, rec in sabi.items():
        parts = d.split(".")
        for i in range(1, max(len(parts) - 1, 1)):
            by_parent.setdefault(".".join(parts[i:]), rec)
    n = 0
    for row in rows:
        rec = sabi.get(row["dominio"]) or by_parent.get(row["dominio"])
        if not rec:
            row["empresa"] = ""
            continue
        n += 1
        cnae = rec.get("cnae")
        div = None
        try:
            div = int(str(int(float(cnae))).zfill(4)[:2])
        except (TypeError, ValueError):
            pass
        sector = next((name for (a, b), name in CNAE_SECTIONS if div is not None and a <= div <= b), "")
        indep = str(rec.get("indep") or "").strip()
        letra = indep[:1].upper() if indep else "U"
        guo, pais = (rec.get("guo") or ""), (rec.get("guo_pais") or "")
        if pais.lower() in ("n.d.", "nd", "-"):
            pais = ""
        consolidado = str(rec.get("consolidacion") or "").upper().startswith("C")
        empleados = rec.get("empleados")
        try:
            empleados = int(float(empleados))
        except (TypeError, ValueError):
            empleados = None
        if letra in ("C", "D") and pais and pais != "ES":
            grupo = f"sí, filial de grupo extranjero ({guo}, {pais})"
        elif letra in ("C", "D"):
            grupo = f"sí, filial de grupo español ({guo})" if guo else "sí, filial"
        elif consolidado and empleados and empleados >= 1000:
            grupo = "sí, cabecera de un grupo"
        elif letra in ("A", "B"):
            grupo = "no, independiente"
        else:
            grupo = "desconocido"
        fc = _excel_date(rec.get("constitucion"))
        ua = _excel_date(rec.get("ultimo_ano"))
        try:
            ingresos = round(float(rec.get("ingresos")))
        except (TypeError, ValueError):
            ingresos = None
        row.update({
            "empresa": rec.get("nombre") or "",
            "nif": rec.get("nif") or "",
            "sector": sector,
            "cnae": str(int(float(cnae))).zfill(4) if div is not None else "",
            "actividad": rec.get("cnae_txt") or "",
            "provincia": rec.get("provincia") or "",
            "comunidad_autonoma": rec.get("comunidad") or "",
            "localidad": rec.get("localidad") or "",
            "facturacion_miles_eur": ingresos,
            "empleados": empleados,
            "datos_del_grupo_entero": "sí" if consolidado else "no",
            "ano_datos": ua.year if ua is not None else "",
            "pertenece_a_grupo": grupo,
            "matriz_global": guo,
            "pais_matriz": pais,
            "independencia": INDEPENDENCIA.get(letra, "desconocido"),
            "fecha_constitucion": fc.date().isoformat() if fc is not None else "",
            "antiguedad_anos": (pd.Timestamp.now().year - fc.year) if fc is not None else "",
            "forma_juridica": rec.get("forma") or "",
            "otras_empresas_mismo_dominio": "; ".join(rec["_otras"][:5]),
        })
        nis2, nis2_sector, dora = clasificar_nis2(row["cnae"], empleados, ingresos)
        row.update({"nis2": nis2, "nis2_sector": nis2_sector, "dora": dora})
    return n


def make_resolver(args):
    if args.system_resolver:
        cands = [("sistema", None)]
    else:
        cands = [("públicos " + ", ".join(args.resolver or DEFAULT_RESOLVERS), args.resolver or DEFAULT_RESOLVERS),
                 ("sistema", None)]
    for label, ns in cands:
        R = DNS(ns, port=args.dns_port)
        st, v, _ = R.query(args.dns_check, "A")
        if st == "ok":
            print(f"Resolvedor DNS: {label}")
            return R
        print(f"Resolvedor {label} no responde ({st}), pruebo el siguiente...")
    sys.exit("No consigo hacer consultas DNS. ¿Estás en una red que bloquea el DNS? Prueba con --system-resolver.")


# --------------------------------------------------------------------------------------
# Excel
# --------------------------------------------------------------------------------------
# (columna, qué es, productos de Hornetsecurity con los que tiene que ver, fuente)
COLUMNAS = [
    ("dominio", "Dominio de la web de la empresa en SABI.", "", "SABI"),
    ("empresa", "Nombre de la empresa.", "", "SABI"),
    ("nif", "NIF.", "", "SABI"),
    ("otras_empresas_mismo_dominio", "Otras empresas de SABI con la misma web.", "", "SABI"),
    ("sector", "Sector (sección CNAE).", "Todos", "SABI"),
    ("cnae", "Código CNAE 2009.", "Todos", "SABI"),
    ("actividad", "Actividad.", "Todos", "SABI"),
    ("provincia", "Provincia.", "", "SABI"),
    ("comunidad_autonoma", "Comunidad autónoma.", "", "SABI"),
    ("empleados", "Empleados del último año disponible.", "Todos (tamaño)", "SABI"),
    ("facturacion_miles_eur", "Ingresos de explotación, en miles de euros.", "Todos (tamaño)", "SABI"),
    ("datos_del_grupo_entero", "sí = las cifras son de todo el grupo.", "", "SABI"),
    ("ano_datos", "Año de las cifras.", "", "SABI"),
    ("pertenece_a_grupo", "Filial de un grupo español o extranjero, cabecera de grupo o independiente. En las filiales "
     "la informática suele decidirse en la central.", "Todos", "SABI"),
    ("matriz_global", "Matriz última del grupo.", "Todos", "SABI"),
    ("pais_matriz", "País de la matriz.", "Todos", "SABI"),
    ("forma_juridica", "Forma jurídica.", "", "SABI"),
    ("nis2", "Según su sector (CNAE) y tamaño: esencial, importante o no. NIS2 obliga a formar a la plantilla y a tener "
     "copias de seguridad. España aún no ha aprobado la ley que la aplica: es una obligación que llega. Aproximado.",
     "Security Awareness Service, backups", "SABI (CNAE) + Directiva NIS2"),
    ("nis2_sector", "Sector NIS2 y anexo (I o II).", "Security Awareness Service, backups", "SABI (CNAE) + Directiva NIS2"),
    ("dora", "sí = sector financiero: le aplica el reglamento europeo DORA de resiliencia digital.",
     "Security Awareness Service, backups", "SABI (CNAE) + Reglamento DORA"),
    ("correo_plataforma", "Dónde están los buzones: Microsoft 365, Google Workspace, hosting, servidor propio...",
     "365 Total Protection / Spam and Malware Protection", "DNS (MX, SPF)"),
    ("correo_filtro", "Filtro de correo de otra empresa delante de los buzones (Proofpoint, Mimecast...). "
     "'ninguno visible' no garantiza que no tenga protección: algunas se integran con Microsoft 365 sin cambiar el MX.",
     "365 Total Protection / Spam and Malware Protection", "DNS (MX)"),
    ("cliente_grupo_hornetsecurity", "Marcas del grupo Hornetsecurity/Proofpoint visibles (MX, SPF, DKIM hse1/hse2, "
     "DMARC o TXT): probablemente ya es cliente.", "Todos", "DNS"),
    ("competencia", "Competidores visibles: filtros de correo, concienciación (KnowBe4, SoSafe...), herramientas DMARC "
     "y backup (Veeam, Acronis...).", "Todos", "DNS"),
    ("mx", "Servidores de correo (MX).", "365 Total Protection / Spam and Malware Protection", "DNS"),
    ("spf", "Política SPF: -all estricta, ~all suave, ?all/+all débil, sin SPF.", "DMARC Manager", "DNS"),
    ("spf_servicios", "Servicios autorizados a enviar correo en su nombre.", "DMARC Manager", "DNS"),
    ("dmarc", "Política DMARC: reject > quarantine > none > sin DMARC.", "DMARC Manager", "DNS"),
    ("dmarc_herramienta", "Herramienta que recibe sus informes DMARC (dmarcian, Valimail...).", "DMARC Manager", "DNS"),
    ("microsoft_365", "Usa Microsoft 365 / Entra ID.", "365 Total Protection, 365 Total Backup, 365 Permission Manager",
     "DNS + Microsoft"),
    ("ms_nombre_tenant", "Nombre con el que aparece en Microsoft (a veces delata el grupo).", "", "Microsoft"),
    ("ms_inicio_sesion", "Managed = cuentas en la nube; Federated = el inicio de sesión lo hace otro sistema.",
     "VM Backup (si es ADFS)", "Microsoft"),
    ("ms_proveedor_identidad", "Sistema de inicio de sesión (ADFS = Windows Server propio).", "VM Backup", "Microsoft"),
    ("intune", "Gestiona sus equipos con Intune: Windows gestionado con Microsoft.", "365 Total Backup", "DNS"),
    ("entra_registro_dispositivos", "Registra equipos en Entra ID: casi seguro Windows.", "365 Total Backup", "DNS"),
    ("teams", "Usa Teams en la nube.", "365 Total Backup, 365 Permission Manager", "DNS"),
    ("skype_propio", "Skype for Business en sus servidores.", "VM Backup", "DNS"),
    ("exchange_propio", "Indicios de Exchange en sus servidores (owa, autodiscover propio...).",
     "Spam and Malware Protection, VM Backup", "DNS"),
    ("sharepoint", "Existe el SharePoint de su tenant (nombre publicado por la empresa en sus firmas DKIM).",
     "365 Total Backup, 365 Permission Manager", "DNS"),
    ("onedrive", "Existe el OneDrive de su tenant.", "365 Total Backup, 365 Permission Manager", "DNS"),
    ("google_workspace", "Usa Google Workspace.", "Spam and Malware Protection", "DNS"),
    ("gestion_apple", "Gestiona Mac/iPhone de empresa (Apple Business Manager, Jamf).", "", "DNS"),
    ("acceso_remoto", "VPN, Citrix o escritorios remotos publicados en internet: servidores propios.", "VM Backup",
     "DNS + crt.sh"),
    ("acceso_remoto_tecnologia", "Tecnología de acceso remoto (Fortinet, Citrix, RDS...).", "VM Backup", "DNS + crt.sh"),
    ("inicio_sesion_propio", "Páginas propias de inicio de sesión (sso, adfs...).", "VM Backup", "DNS + crt.sh"),
    ("servidores_publicados", "Servidores publicados (vCenter, backup, FTP...).", "VM Backup", "DNS + crt.sh"),
    ("n_subdominios_certificados", "Subdominios con certificado: tamaño de su presencia en internet.", "Todos (tamaño)",
     "crt.sh"),
    ("emisores_certificados", "Quién emite sus certificados.", "", "crt.sh"),
    ("dns_proveedor", "Quién le gestiona el DNS.", "", "DNS"),
    ("saas", "Aplicaciones en la nube detectadas (cuantas más, más digitalizada).", "Todos", "DNS"),
    ("web", "Dirección final de su web.", "", "Web oficial"),
    ("web_responde", "Su web responde.", "", "Web oficial"),
    ("web_tecnologias", "Tecnologías de su web (IIS = servidor Windows).", "VM Backup", "Web oficial"),
    ("web_proteccion_cdn_waf", "Web detrás de un servicio de protección o aceleración (Cloudflare, Akamai...): "
     "informática más profesional.", "Todos", "Web oficial + red de la IP"),
    ("web_cabeceras_seguridad", "Ajustes de seguridad de su web.", "Todos", "Web oficial"),
    ("certificaciones", "Certificaciones que menciona su web (ISO 27001, ENS, ISO 22301, TISAX...). ISO 27001, ENS y "
     "TISAX obligan a formar a la plantilla; ISO 22301 exige copias y continuidad. Que no salga no significa que no "
     "la tenga.", "Security Awareness Service, backups", "Web oficial"),
    ("certificaciones_url", "Página donde aparecen.", "", "Web oficial"),
    ("empleo_url", "Su página o portal de empleo.", "", "Web oficial"),
    ("empleo_ofertas", "Ofertas enlazadas en su página de empleo.", "", "Web oficial"),
    ("empleo_tecnologias", "Tecnologías que piden (Veeam, VMware, Hyper-V, Microsoft 365...). Foto del momento.",
     "VM Backup, 365 Total Backup", "Web oficial"),
    ("empleo_puestos_it", "Puestos de informática que buscan (sistemas, ciberseguridad, soporte).", "Todos",
     "Web oficial"),
    ("empleo_menciona_backup", "Sus ofertas hablan de copias de seguridad.", "VM Backup, 365 Total Backup",
     "Web oficial"),
    ("estado_dns", "ok / no_existe / error_dns.", "", "DNS"),
    ("errores", "Fuentes que fallaron (se reintentan al relanzar el script).", "", ""),
]
AVISOS = [
    ("SABI", "Licencia académica de la UCM: solo para fines educativos (proyecto del bootcamp). No se puede ceder a "
             "terceros ni usar con fines comerciales."),
    ("Fuentes", "Solo información pública: DNS que publica cada empresa, páginas públicas de Microsoft, su web "
                "oficial (respetando robots.txt) y registros públicos de certificados. Nada de datos de personas."),
]


def write_excel(path, rows):
    from openpyxl.styles import Alignment, Font, PatternFill
    datos = pd.DataFrame(rows)
    cols = [c for c, *_ in COLUMNAS if c in datos.columns]
    datos = datos[cols].sort_values(["empresa", "dominio"] if "empresa" in cols else ["dominio"])
    leyenda = pd.DataFrame([c for c in COLUMNAS] + [(a, b, "", "") for a, b in AVISOS],
                           columns=["columna", "qué es", "productos relacionados", "fuente"])
    path = Path(path)
    try:
        xw = pd.ExcelWriter(path, engine="openpyxl")
    except PermissionError:
        path = path.with_name(f"{path.stem}_{time.strftime('%H%M%S')}{path.suffix}")
        xw = pd.ExcelWriter(path, engine="openpyxl")
    with xw:
        for name, df in (("Datos", datos), ("Leyenda", leyenda)):
            _clean(df).to_excel(xw, sheet_name=name, index=False)
            ws = xw.sheets[name]
            ws.freeze_panes = "B2" if name == "Datos" else "A2"
            if ws.max_row > 1:
                ws.auto_filter.ref = ws.dimensions
            for c in ws[1]:
                c.font = Font(bold=True, color="FFFFFF")
                c.fill = PatternFill("solid", fgColor="1F3A5F")
                c.alignment = Alignment(vertical="center")
            for col in ws.columns:
                vals = [len(str(c.value)) for c in list(col)[:300] if c.value is not None]
                ws.column_dimensions[col[0].column_letter].width = min(max(vals + [8]) + 2, 60 if name == "Datos" else 90)
    return path


def print_summary(rows):
    ok = [r for r in rows if r.get("estado_dns") == "ok"]
    n = lambda c, v="sí": sum(r.get(c) == v for r in ok)  # noqa: E731
    print(f"\nEmpresas con dominio que responde: {len(ok)} de {len(rows)}")
    print(f"Microsoft 365: {n('microsoft_365')}  |  Google Workspace: {n('google_workspace')}  |  "
          f"con filtro de correo visible: {sum(r.get('correo_filtro') != 'ninguno visible' for r in ok)}  |  "
          f"clientes del grupo: {sum(bool(r.get('cliente_grupo_hornetsecurity')) for r in ok)}")
    print(f"Intune: {n('intune')}  |  SharePoint: {n('sharepoint')}  |  Exchange propio: "
          f"{sum(bool(r.get('exchange_propio')) for r in ok)}  |  acceso remoto publicado: "
          f"{sum(bool(r.get('acceso_remoto')) for r in ok)}")
    print(f"Sin DMARC o en p=none: {sum(r.get('dmarc') in ('sin DMARC', 'none') for r in ok)}  |  "
          f"certificaciones en su web: {sum(bool(r.get('certificaciones')) for r in ok)}  |  "
          f"NIS2 esencial/importante: {sum(r.get('nis2') in ('esencial', 'importante') for r in ok)}")


# --------------------------------------------------------------------------------------
# Programa principal
# --------------------------------------------------------------------------------------
STAGES = ("dns", "dns_extra", "microsoft", "m365_extra", "web", "web_extra", "crtsh", "subs")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Datos públicos de las empresas de SABI para Hornetsecurity.")
    ap.add_argument("sabi", nargs="+", help="una o varias exportaciones de SABI (hoja Resultados); se admite "
                                            "SABI_Export_*.xlsx")
    ap.add_argument("-o", "--salida", help="Excel de salida (por defecto Datos_empresas_Hornetsecurity.xlsx)")
    ap.add_argument("--cache-dir", help="carpeta de caché (por defecto .cache_dominios junto a la exportación)")
    ap.add_argument("--limit", type=int, help="procesar solo las N primeras empresas (para probar)")
    ap.add_argument("--refresh", action="store_true", help="ignorar la caché y volver a consultar todo")
    ap.add_argument("--solo-excel", action="store_true", help="no consultar nada: rehacer el Excel con la caché")
    ap.add_argument("--no-microsoft", action="store_true")
    ap.add_argument("--no-web", action="store_true", help="no visitar las webs")
    ap.add_argument("--no-web-extra", action="store_true", help="solo la página de inicio (sin certificaciones ni empleo)")
    ap.add_argument("--no-crtsh", action="store_true", help="saltar crt.sh (es la parte más lenta)")
    ap.add_argument("--crtsh-expired", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--workers", type=int, default=24, help=argparse.SUPPRESS)
    ap.add_argument("--web-workers", type=int, default=16, help=argparse.SUPPRESS)
    ap.add_argument("--ms-workers", type=int, default=6, help=argparse.SUPPRESS)
    ap.add_argument("--crt-workers", type=int, default=3, help=argparse.SUPPRESS)
    ap.add_argument("--resolver", action="append", help=argparse.SUPPRESS)
    ap.add_argument("--system-resolver", action="store_true", help="usar el DNS del sistema")
    ap.add_argument("--dns-port", type=int, default=53, help=argparse.SUPPRESS)
    ap.add_argument("--dns-check", default="example.com", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)

    sabi, archivos = cargar_sabis(args.sabi)
    origen = Path(archivos[0]).resolve().parent
    if not args.cache_dir:
        cands = [origen / ".cache_dominios", Path.cwd() / ".cache_dominios"]
        found = next((c for c in cands if (c / "dns").is_dir()), None)
        args.cache_dir = str(found or cands[0])
        if found:
            print(f"Caché encontrada en {found}")
    domains = list(sabi)[: args.limit] if args.limit else list(sabi)
    print(f"{len(domains)} dominios a procesar")
    out = args.salida or str(origen / "Datos_empresas_Hornetsecurity.xlsx")
    cache = Cache(args.cache_dir)
    t0 = time.time()
    data = {d: {} for d in domains}
    if args.solo_excel:
        if not (Path(args.cache_dir) / "dns").is_dir():
            sys.exit(f"No encuentro la caché en {Path(args.cache_dir).resolve()}. Indícala con --cache-dir.")
        print("Modo --solo-excel: no se consulta nada")
    else:
        R = make_resolver(args)
        try:
            for d, v in run_stage("dns", domains, lambda d: collect_dns(d, R), args.workers, cache,
                                  args.refresh).items():
                data[d]["dns"] = v
            live = [d for d in domains if data[d]["dns"].get("estado") == "ok"]
            for d, v in run_stage("dns_extra", live, lambda d: collect_dns_extra(d, R), args.workers, cache,
                                  args.refresh).items():
                data[d]["dns_extra"] = v
            if not args.no_microsoft:
                for d, v in run_stage("microsoft", live, collect_microsoft, args.ms_workers, cache,
                                      args.refresh).items():
                    data[d]["microsoft"] = v
                con_tenant = [d for d in live if ((data[d].get("microsoft") or {}).get("openid") or {}).get("tenant_id")]
                for d, v in run_stage("m365_extra", con_tenant,
                                      lambda d: collect_m365_extra(d, R, data[d]["dns"], data[d].get("microsoft")),
                                      args.ms_workers, cache, args.refresh).items():
                    data[d]["m365_extra"] = v
            if not args.no_web:
                for d, v in run_stage("web", live, collect_web, args.web_workers, cache, args.refresh).items():
                    data[d]["web"] = v
                if not args.no_web_extra:
                    con_web = [d for d in live if (data[d].get("web") or {}).get("estado") == "ok"]
                    print("  (como mucho 10 páginas por web, respetando robots.txt; no visita LinkedIn ni InfoJobs)")
                    for d, v in run_stage("web_extra", con_web, lambda d: collect_web_extra(d, data[d]["web"]),
                                          args.web_workers, cache, args.refresh).items():
                        data[d]["web_extra"] = v
            if not args.no_crtsh:
                print("  (crt.sh es lento y a veces falla; puedes pararlo con Ctrl+C y relanzar más tarde)")
                for d, v in run_stage("crtsh", live, lambda d: collect_crtsh(d, args.crtsh_expired),
                                      args.crt_workers, cache, args.refresh).items():
                    data[d]["crtsh"] = v
                with_crt = [d for d in live if (data[d].get("crtsh") or {}).get("estado") == "ok"]
                for d, v in run_stage("subs", with_crt, lambda d: collect_subs(d, R, data[d]["crtsh"]),
                                      args.workers, cache, args.refresh).items():
                    data[d]["subs"] = v
        except KeyboardInterrupt:
            print("\n\nInterrumpido. Lo recogido está en la caché: vuelve a lanzar el mismo comando para continuar.\n"
                  "Genero el Excel con lo que hay hasta ahora...")
    for d in domains:  # lo no consultado en esta ejecución se toma de la caché si existe
        for stage in STAGES:
            if stage not in data[d]:
                c = cache.get(stage, d)
                if c is not None:
                    data[d][stage] = c
    rows = [analyze(d, data[d]) for d in domains]
    apply_sabi(rows, sabi)
    path = write_excel(out, rows)
    print_summary(rows)
    print(f"\nListo en {(time.time() - t0) / 60:.1f} min. Resultado: {path}")
    return path


if __name__ == "__main__":
    main()
