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