# Changelog

## v0.1.0
- Public release of the project.

## v0.1.1
- Fixed an issue where the chart sizing on the dashboard was too compact, causing data to be unreadable.
- Added example screenshots to the README.md

## v0.2.0
- Added installer scripts and tests to facilitate setting up the project and configuring it out of the box. 

## v0.3.0
- Added backup and restore functionality, with the option to also save backups to a connected USB flash drive
- Added Uninstall scripts to the project

## v0.4.0
- Added the Athena server agent that handles server adminstration tasks
- Added a Maintenance panel on the Admin page that controls the server agent, allowing admins to see server health, run server and athena updates, and make backups

## v0.4.1
- Formatting fixes in the Maintenance tab
- Added Athena project size, and Athena database sizes to the Pie Chart on the Maintenance tab
- Added missing entries to filter from on the audit log

## v0.5.0
- Added the ability to book appointments with existing clients
- Added a "Navigator Availability" section in the admin panel, where admins can set the appointment availibility of their Digital Navigators
- Added the ability to block off days on the calendar for both a single navigator, and for the entire Digital Navigation staff
- Added appointment offsets, so available appointment times are staggered in a Digital Navigator's schedule
- Added a new calendar tab that allows Digital Navigation staff to see upcoming and past appointments

## v0.5.1
- Improved the workflow when marking a appointment as completed from the calendar. Athena will now ask the user if they want to also log the appointment
- Added auto-fill of appointment details into the log appointment dialog when the dialog is opened from completing an appointment on the calendar

## v0.6.0
- Admins can now check for and install new Athena versions from the Maintenance tab
- Added a GitHub Action that attaches the install files and a checksum to each release

## v0.7.0
- Athena can now email clients about their appointments: a confirmation when an appointment is booked, a reminder 24 hours before, a follow-up 24 hours after a navigator marks it completed, and notices when it is rescheduled or cancelled
- Added an "Email" tab to the Admin page where admins write the subject and message of each email, with bold, italic, underline, and links, and {placeholders} for the client, navigator, and appointment details
- Admins can send a test email from the Email tab to preview how each email looks
- Added a "mailer" service that sends the queued emails. Athena only sends email and never receives any
- Mail server settings (SMTP, for example a Gmail account with an app password) are set in the server's .env file; see the README for details
- Added mail server setup to the installer script

## v0.8.0
- Security: Athena's installed files in /opt/athena now belong to root, and no other account on the server can change them
- Security: The web app now runs as user ID 10001, which no account on the server uses, so only the web app can send jobs to the server agent
- Security: Installing an Athena update, or re-running install.sh, now downloads the newest PostgreSQL, Caddy, Python, and Node images
- Security: Athena now makes its own certificate authority, limited to the server's address, instead of using Caddy's. Staff computers must install the new certificate and remove the old "Caddy Local Authority"
- Security: Limited the secrets exposed to the database container by removing unnecessary secrets from the scope of the database.
- Security: Logged database errors no longer include patron details, and each container keeps at most 50 MB of logs
- Security: The server agent now reads each request file in a way that can't be raced
- Security: Fixed an issue where the web build runs npm install scripts as root
- Security: Dependabot now opens weekly update PRs, with a 7 day wait on new versions and no automatic PostgreSQL major updates
- Security: The server health check runs in a locked down sandbox, and the USB backup in a lighter sandbox
- Security: HSTS raised to one year
- Security: Release workflow's checkout action is now pinned to a commit
- Fixed an issue where the value of RETENTION_DAYS in the .env was not being used
- Fixed an issue where large IDs, integers, and dates are handled properly 
- Backups now include Athena's certificate authority from /etc/athena/ca. Backups from older versions restore everything except their old certificate authority
- Added "Update Athena's containers" to the Updates card on the Maintenance page, so their security fixes can be installed between Athena releases
- Every pull request now runs the full test suites and security scans in GitHub Actions, and must pass them before it can be merged
- Sending a test email shows why it failed again, instead of a generic message (false positive report from CodeQL)
- Removed unnecessary pycache files from the project repo

## v0.9.0
- Security: The email editor now only accepts bold, italic, underline, and links. This mitigates the Quill HTML export cross-site scripting issue (CVE-2025-15056 / GHSA-v3m3-f69x-jf25), which has no fixed Quill release yet
- The client page now has an "Upcoming appointments" section showing each appointment's date and time, location, Digital Navigator, and notes, with a "Book appointment" button that uses the same booking form as the calendar. It shows the same appointments as the calendar, so booking or deleting on either page shows up on the other
- The Devices section on the client page now sits below Appointments
- Appointments can now be given a location when they are booked, chosen from the locations set up on the Admin page. Appointments booked before this release have no location
- Clarified the sections of the client view with more precise headings

## v0.9.1
- Emails can now say where each appointment is. The new {appointment_location} placeholder is filled with the location the appointment was booked at. The old {library_location} placeholder is now {library_address} (the "Where appointments happen" box on the Email tab is now "Library address"), and the default emails end with it. Templates you already customized are updated automatically; check that the Email tab's address box holds your library's address
- Updated dependency *psycopg* from **3.3.9** to **3.3.10**
- Updated dependency *psycopg-binary* from **3.3.9** to **3.3.10**
- Updated dependency *sqlalchemy* from **2.1.9** to **2.1.10**
- Updated dependency *cryptography* from **51.0.0** to **51.0.1**
- Updated dependency *chart.js* from **4.6.2** to **4.6.3**
- Updated dependency *vite* from **8.4.1** to **8.4.2**

## v0.9.2
- Digital Navigators can now book appointments on any other Digital Navigator's schedule. When booking, the "Digital Navigator" box now shows for navigators too (not admin only). By default, the current default is set to the signed in tech record of the user.
- Digital Navigators can now reschedule, cancel, reopen a canceled appointment, and delete appointments booked on another Digital Navigator's schedule. Marking an appointment Completed or No-show is still limited to the Digital Navigator the appointment is booked with (and admins).
- Appointments can now be booked for someone who is not a client yet, by name. Athena sends them no emails until their client record exists. These appointments show on the calendar with a dashed outline and "(new)", and their details have a "Create client record" button. The record has to be created before the appointment can be marked Completed, which also means before it is logged. Once the record is added, the 24-hour reminder is queued if it is still ahead, and the follow-up email goes out 24 hours after the appointment is marked completed, as usual
- The name saved for someone who never becomes a client is erased when the booking is deleted, and 30 days after the appointment date otherwise (the nightly purge does this)
- Clients can now be marked as taking part in the Laptop ConneCT program. In the client form, "Check Laptop ConneCT Eligibility" opens an eligibility checklist. Athena confirms the client is eligible and asks for the laptop's serial number. Client get a red laptop flag on their page, with the serial number, the date the intake was done and the answers.
- The dashboard has a new "Generate Laptop ConneCT Report" button, on the right across from the calls-waiting button. It downloads a CSV of every Laptop ConneCT participant: name, email and phone (when they have them), intake date, serial number and the four eligibility answers. Because it holds client details, each download is recorded in the audit log (who, and how many rows). 
- Reformatted the "calls waiting for a response" button on the Dashboard.
- Fixed an issue with the dashboard's custom date range not allowing the user to select the end date of the custom range.
- Marking a client as a Laptop ConneCT participant now also adds the program's laptop to their devices automatically.

## v0.9.3
- The Email tab on the Admin page now has an "Email queue" table showing emails due in the next month, and emails sent or not sent in the past week, with the reason for any that failed or were skipped
- Fixed an issue where devices were unable to be added while creating a client from the Calendar 
- Appointments can now be booked or moved outside of a Digital Navigator's normal availability, with a custom time. Athena will show a warning, refuse double-booking, and notes the override in the audit log
- Updated dependency *pyotp* from **2.12.4** to **2.12.5**
- Updated dependency *vite* from **8.4.2** to **8.4.4**
- Updated dependency *vue-router* from **5.6.1** to **5.7.1**