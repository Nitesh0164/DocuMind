# Information Security Policy

Tavrel Instruments, version 4.1, valid from 1 March 2026. Owner: Chief Information Security Officer. Classification: Internal. This is a fictional sample document. The company, its products and its people do not exist.

Our customers trust us with temperature records that decide whether vaccines and food can be used. This policy describes how we protect these records, our own knowledge and the personal data of our employees. It applies to everybody who uses systems of Tavrel Instruments: employees, agency workers, interns, contractors and suppliers with remote access.

## Roles

| Role | Responsibility |
|---|---|
| Executive board | Approves this policy and provides the budget |
| Chief Information Security Officer (CISO) | Maintains the policy, decides on exceptions, reports to the board every quarter |
| Data Protection Officer | Advises on personal data, contact for authorities, privacy@tavrel.example |
| Security Team | Monitors systems, handles incidents, security@tavrel.example |
| Service Desk | First contact for all users, extension 4400, accepts emergency calls day and night |
| System owners | Decide who gets access to a system, and review it |
| All users | Follow this policy and report anything suspicious |

## Reading guide

The word "must" marks a requirement without exception, unless one has been approved according to section 11. "Device" means any laptop, telephone, tablet or storage medium that holds company data. "Monitor" refers to the measuring devices that we produce, not to a computer screen.

The policy is reviewed once per year, and additionally after every incident of severity 1. Employees are informed about changes by email and must confirm in the learning portal that they have read them. Detailed technical standards are published by the Security Team and have the same force as this document.

# 1. Classification of information

## 1.1 Four levels

Every document and every data set has one of four levels. The author decides on the level. If no level is given, treat the document as Internal.

| Level | Examples | Who may see it |
|---|---|---|
| Public | Product manuals, press releases, job advertisements | Everybody |
| Internal | Intranet pages, organisation charts, this policy | All employees and contractors |
| Confidential | Customer contracts, price calculations, personnel files | Named persons or groups who need it for their work |
| Restricted | Encryption keys, unpublished patents, merger plans | Persons on a list that a board member has approved |

## 1.2 Handling

Confidential documents must be stored in the document system, not on the local drive of a laptop. They may be sent by email only if the attachment is encrypted, and the password must be given through a different channel, for example by telephone. Restricted documents must not be sent by email at all.

Printed documents from the level Confidential upwards must be collected from the printer immediately. The printer deletes jobs that were not collected within two hours. For disposal, use the locked grey containers on each floor, not the paper recycling bins. The containers are emptied by a certified service provider every two weeks.

## 1.3 Labels

Documents that leave the company must carry their level in the footer, except for those at the level Public. Labels are set with the template menu of the office software. Changing the level of a Confidential document to a lower one requires the consent of the author or their manager. Restricted documents are numbered, and each copy is recorded with the name of its recipient.

## 1.4 Clean desk

At the end of the working day, documents and storage media must be locked away. Whiteboards in meeting rooms must be wiped after use. Cleaning staff are instructed to report documents that were left in meeting rooms to the reception. The Security Team checks a random floor in each quarter and leaves a friendly reminder on the desk when something was forgotten.

# 2. Accounts and passwords

## 2.1 Personal accounts

Every user has one personal account. Accounts must not be shared, not even during holidays or illness. If a colleague needs access to your files while you are away, the Service Desk can arrange it with the approval of your manager. Functional mailboxes are used by a group, but each member signs in with their own account.

## 2.2 Password rules

Passwords must not contain your name, the name of the company or a year. They must not be used for any other service, and in particular not for private ones. We do not require regular changes for personal accounts, because people then tend to choose weaker passwords. A password must be changed immediately if there is any suspicion that somebody else knows it.

| Type of account | Minimum length | Change required |
|---|---|---|
| Personal account | 14 characters | Only after suspicion |
| Administrator account | 18 characters | Every 180 days |
| Service account, used by software | 32 characters, random | Every 12 months |
| Supplier account for remote access | 16 characters | Every 90 days |
| Telephone or tablet, code | 8 digits | Only after suspicion |

All employees receive a licence for the password manager. Store passwords there and nowhere else. Browsers, spreadsheets and notes on paper are not permitted. The master password is the only one that you have to remember.

## 2.3 Second factor

A second factor is required for every sign-in from outside the company network, and for administrator accounts in all cases. Approved methods are the authenticator app and the hardware key. Codes by text message are no longer accepted. If you receive a request to confirm a sign-in that you did not start, reject it and inform the Service Desk immediately.

## 2.4 Locked accounts

After eight failed attempts, an account is locked for 30 minutes. The Service Desk can unlock it earlier, after it has called you back on the telephone number in the personnel system. It will never ask for your password. Anyone who asks for it, even in the name of the Service Desk or the board, is trying to deceive you.

# 3. Access rights

## 3.1 Principle

Users receive only the rights that they need for their current tasks. Rights are requested through the Service Desk portal, approved by the system owner and recorded. Managers cannot approve access for themselves.

## 3.2 Changes and departures

When an employee changes to another department, the old rights are removed no later than four weeks after the move. This gives enough time for a proper handover. When somebody leaves the company, all accounts are disabled by 18:00 on the last working day. In the case of a dismissal without notice, the People Team informs the Security Team by telephone, and access is blocked within 30 minutes.

## 3.3 Reviews

System owners review all access rights in their systems every six months. Rights of administrators are reviewed every three months. The result must be documented, even if nothing has changed. Rights that are not confirmed within two weeks of the reminder are removed automatically.

## 3.4 Administrators

Administrators have a separate account for administrative work. They must not read emails or browse the web with it. Administrative access to production systems is only possible through the jump server, where sessions are recorded. The recordings are kept for 60 days and may only be viewed by two people together, one of whom belongs to the works council.

## 3.5 Emergency access

For emergencies, there are two sealed envelopes with administrator passwords in the safe of the reception in Lindenau. Opening an envelope must be reported to the CISO on the same day. The password is changed afterwards, and the envelope is replaced within three working days.

# 4. Devices

## 4.1 Laptops and telephones

Company devices are encrypted and managed centrally. Users must not turn off the encryption, the firewall or the virus scanner. Software is installed from the company portal. If a program that you need is missing, ask the Service Desk, which answers such requests within five working days.

Lock the screen whenever you leave your desk, even for a moment. As a safety net, laptops lock themselves after five minutes without input, and telephones after one minute. During presentations, the delay can be extended to 60 minutes with the presentation mode.

## 4.2 Lost or stolen devices

Report a lost or stolen laptop or telephone to the Service Desk within one hour after you have noticed it, at any time of day or night. Do not wait to see if it turns up again. The Service Desk locks the device remotely and deletes the data on it, usually within 15 minutes after your call. Nobody is punished for losing a device. Reporting it late, however, can be treated as a violation of this policy.

An access badge is less urgent. If it is lost, inform the reception by the end of the next working day, so that it can be blocked. A replacement is free of charge the first time, and costs 20 euros from the second time onwards.

## 4.3 Private devices

Private laptops and telephones may only be connected to the guest network. Reading company emails on a private telephone is permitted if the management app is installed. The app separates company data from private data, and only the company part can be deleted remotely. Private storage media must not be connected to company devices.

## 4.4 USB sticks

Only encrypted USB sticks issued by the Service Desk may be used. They are intended for exceptional cases, such as delivering measurement data to a customer without a network connection. If you find a USB stick, do not plug it in. Hand it to the Security Team, which examines it on an isolated computer.

## 4.5 Updates

The Service Desk distributes updates automatically. A restart can be postponed for a maximum of three days. For servers and network equipment, the time limits depend on the severity of the vulnerability:

| Severity of the vulnerability | Systems reachable from the internet | Internal systems |
|---|---|---|
| Critical | 48 hours | 7 days |
| High | 7 days | 21 days |
| Medium | 30 days | 60 days |
| Low | With the next regular maintenance | With the next regular maintenance |

If no update is available, the system owner and the Security Team agree on a workaround, for example by disconnecting the system from the internet.

# 5. Buildings and visitors

## 5.1 Zones

The sites are divided into three zones. The green zone, with the reception and the canteen, is open to visitors. The yellow zone covers offices and production, and requires a badge. The red zone covers the server rooms and the calibration laboratory. It requires a badge and a personal code, and every entry is recorded. Doors to the red zone close by themselves and give a signal if they stay open for longer than 30 seconds. They must never be held open with a wedge or a box.

## 5.2 Badges

Wear your badge visibly while you are in the building, and take it off when you leave. Badges are personal and must not be lent to anyone. Every person must hold their own badge against the reader, even if a door is already open. This also applies to groups that come back from lunch together.

Tailgating is the most common way for strangers to enter a building. If an unknown person without a visible badge comes in behind you, speak to them politely, ask whom they are visiting and accompany them to the reception. If you do not feel safe doing this, do not confront the person. Call the reception on extension 4100 instead.

## 5.3 Visitors

Visitors register at the reception, show an identity document and receive a visitor badge that is valid for one day. They must be accompanied at all times in the yellow and red zones. The host is responsible for making sure that the badge is returned. Visits to the red zone must be announced to the Security Team two working days in advance.

## 5.4 Cameras

Cameras monitor the entrances, the loading bays and the corridor in front of the server rooms. There are no cameras in offices, break rooms or changing rooms. Signs at the entrances point out the recording. The recordings are only viewed if there is a specific reason, in the presence of the Data Protection Officer.

## 5.5 Deliveries

Parcels are accepted at the loading bay, not at the reception. Drivers do not enter the building. Deliveries for the red zone are opened and checked in a separate room before they are brought inside. Unexpected parcels without a sender are not opened. The Security Team decides what happens to them.

# 6. Storing and deleting data

## 6.1 Personal data

Personal data is processed according to the General Data Protection Regulation (GDPR). Collect only what you need, and use it only for the purpose for which it was collected. New systems that process personal data must be entered in the register of processing activities before they are used. Requests from people who want to know what we have stored about them must be forwarded to the Data Protection Officer within two working days.

## 6.2 Retention periods

Data must be deleted when its retention period ends. The periods begin at the end of the event that is named in the table.

| Data | Retention period | Begins with |
|---|---|---|
| Video recordings of the entrances | 21 days | Recording |
| Entries recorded by badge readers | 90 days | Entry |
| Visitor register | 6 months | Visit |
| Documents of unsuccessful applicants | 6 months | Rejection |
| Log files of servers | 12 months | Log entry |
| Personnel files | 3 years | End of employment |
| Temperature records stored for customers | 5 years | Measurement |
| Invoices and contracts | 10 years | End of the financial year |

If there is a legal dispute, the legal department can order that certain data is kept for longer. The order must be given in writing and is reviewed every six months.

## 6.3 Deleting storage media

Storage media that leave the company must be erased with the approved software or destroyed. The Service Desk keeps a record of each device with its serial number, the method and the name of the person who carried it out. Devices that held Restricted information are always destroyed. Returned monitors from customers are reset before they are repaired or recycled, and the customer receives a confirmation on request.

# 7. Backup and recovery

## 7.1 Backups

Servers are backed up every night. Laptops are not backed up, which is another reason to keep your files in the document system. One copy of each backup is stored at a second site, and one copy cannot be changed or deleted by anybody during its retention period.

| Type of backup | Created | Kept for |
|---|---|---|
| Daily | Every night at 23:00 | 35 days |
| Weekly | Sunday | 12 weeks |
| Monthly | First day of the month | 13 months |
| Annual | 31 December | 7 years |

## 7.2 Restoring files

Users can restore earlier versions of a document on their own for 45 days. After that, the Service Desk can help. A restore test of a complete server takes place in every quarter. Once per year, the failure of the whole data centre in Lindenau is rehearsed.

## 7.3 Recovery targets

The customer portal must be available again within four hours after a failure, with a data loss of no more than 15 minutes. For production control in Ostervik, the target is eight hours. For all other systems it is three working days. System owners must tell the CISO if a target cannot be reached.

## 7.4 Crisis team

If several important systems fail at the same time, the crisis team takes over. It consists of the CISO, a member of the board, the head of IT and the head of communications. It meets within 90 minutes, if necessary by telephone. Only the head of communications speaks to the press and on social media.

# 8. Networks, remote work and travel

## 8.1 Remote access

Connections from outside use the company VPN. It starts automatically when a laptop is not in a company network. Public Wi-Fi, for example in hotels or trains, may be used with the VPN. Conversations about Confidential topics must not take place where others can listen. A privacy filter for the screen is available free of charge and must be used in trains and aeroplanes.

## 8.2 Travel to countries with an increased risk

The Security Team publishes a list of countries with an increased risk. For these destinations, you must not take your normal laptop. Ask the Service Desk for a loan laptop at least ten working days before the departure. It contains only the files for that trip, and it is erased after your return. Telephones are replaced by a loan device as well.

At borders, officials may ask you to unlock a device. Cooperate, do not argue, and inform the Security Team as soon as possible. Change your password from another device on the same day.

## 8.3 Encryption

Data must be encrypted whenever it is transmitted over a network. For web services, at least TLS 1.2 is required. Stored data from the level Confidential upwards is encrypted with AES and a key length of 256 bits. Employees must not develop encryption methods of their own. The Security Team manages the keys and replaces them every two years.

## 8.4 Cloud services and AI tools

Only services from the approved list may be used for company data. A new service is examined by the Security Team, which takes about 15 working days. Texts at the level Internal may be entered into the approved AI assistant. Confidential and Restricted information and personal data must never be entered into any AI tool. You remain responsible for the results, so check them before you use them.

# 9. Incidents

## 9.1 What counts as an incident

An incident is any event that endangers the confidentiality, integrity or availability of information. Examples are a suspicious email in which you clicked on a link, an unexpected change in temperature records, a letter that was sent to the wrong customer, or an unlocked door to the server room. Report too much rather than too little.

## 9.2 How to report

Call the Service Desk and describe what happened. Do not turn off the device, because traces in the memory would be lost. Disconnect it from the network instead. Do not try to investigate on your own, and do not delete anything. Suspicious emails are reported with the button in the email program.

## 9.3 Severity and response

| Severity | Description | First response | Update to those affected |
|---|---|---|---|
| 1 | Customer data stolen, or production stopped | 20 minutes | Every hour |
| 2 | Important system affected, or several accounts taken over | 1 hour | Every 4 hours |
| 3 | Single device or account affected | 4 hours | Daily |
| 4 | No damage, for example a blocked attack | 2 working days | At the end |

The Security Team determines the severity and can change it during the investigation. For severity 1, the CISO is called at any time of day, and the board is informed within two hours.

## 9.4 Incidents with personal data

If personal data is affected, the Data Protection Officer must be informed no later than four hours after the discovery. The officer decides whether the authority has to be notified, for which the law allows 72 hours. People whose data is affected are informed if there is a high risk for them. Employees must not contact the authority or customers on their own initiative.

## 9.5 Learning from incidents

After each incident of severity 1 or 2, a review takes place within ten working days. It describes the cause, what worked well and what has to be improved. The report does not name individuals. Measures are tracked in a list that the CISO presents to the board.

# 10. Training and suppliers

## 10.1 Training

New employees complete the security course within their first 30 days. It takes about 50 minutes. Accounts of people who have not completed it by then are restricted to email and the learning portal. A shorter refresher is mandatory every year. Software developers also attend a two-day workshop on secure programming every second year.

Six times per year, the Security Team sends a simulated phishing email. The results are evaluated per department and never per person. Those who click on the link see a short explanation and do not face any consequences.

## 10.2 Suppliers

Suppliers with access to Confidential information sign a confidentiality agreement and answer a questionnaire about their security before the contract is signed. Important suppliers are examined again every two years. Remote access for maintenance is only opened when it is needed, for a maximum of eight hours, and an employee must observe the session.

Contracts must state that the supplier reports security incidents to us within 24 hours. At the end of the contract, the supplier confirms in writing that our data has been deleted.

## 10.3 Secure development

Source code is stored in the central repository. Every change is checked by a second person before it is released. Passwords and keys must not be part of the source code. Firmware of our monitors is signed, and the devices refuse files without a valid signature. An external company tests the customer portal for weaknesses once per year, and before each major release.

# 11. Exceptions and violations

## 11.1 Exceptions

Sometimes a rule cannot be followed, for example because an old machine needs outdated software. Requests for an exception are sent to the CISO with a description of the reason, the risk and the planned protection. An exception is valid for a maximum of nine months and can be extended once. All exceptions are listed in a register that is available to auditors.

## 11.2 Violations

Anyone who violates this policy intentionally or with gross negligence must expect consequences under employment law. For suppliers, a violation can lead to the end of the contract. People who report their own mistake immediately are not punished for it. We want to hear about problems early, because most damage occurs when they are kept secret.

## 11.3 Audits

Internal Audit examines each section of this policy at least once every three years. The calibration laboratory and the customer portal are also audited by an external body each year. Departments receive the results within four weeks and have 60 days to correct any shortcomings. Findings that are still open after this time are reported to the board.
