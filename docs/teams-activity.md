# Teams activity delivery

The mocked user-teamwork adapter uses an explicitly approved HTTPS app URL, declared Teams activity type and unique local-account-to-Entra-object-ID mapping. A recipient must separately opt in to Teams activity in notification preferences. The worker reads only unread feedback notifications the recipient still has permission to access, creates a durable delivery row per recipient/notification, checks permissions and preferences again before sending, and sends generic text with an authenticated landing URL. No names, feedback, assignment titles or marks appear in a pop-up. The same chainId is reused after throttling and retryable failures. A revoked account, changed mapping, read notification or opted-out recipient is cancelled. Provider permission errors require attention; interrupted in-flight delivery remains processing for reviewed operator recovery.

No live Graph calls or scheduler are configured by default. College IT must approve the installed Teams app, permissions, activity type, verified account mapping and tenant authentication before deployment. Teams/OS notification settings remain under recipient control. IV-specific notices remain in their separate app inbox for now.

Microsoft documentation: https://learn.microsoft.com/graph/api/userteamwork-sendactivitynotification?view=graph-rest-1.0.
