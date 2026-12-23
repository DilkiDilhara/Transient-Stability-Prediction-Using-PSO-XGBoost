# Upload to GitHub

Suggested repository name: pso-xgboost-transient-stability

Suggested description: Early transient stability prediction on the IEEE 39-bus system using PSO-tuned XGBoost, contingency-grouped validation, and voltage/frequency measurements.

## Browser upload

1. Extract the project ZIP.
2. Sign in at https://github.com and create a repository.
3. Enter the name and description and choose public or private visibility.
4. Leave automatic README, license, and ignore-file options unchecked.
5. Create the repository and choose the link to upload an existing file.
6. Drag the extracted project contents and subfolders into the upload area. Keep README.md at the repository root.
7. Commit with the message “Add transient stability prediction project”.
8. Check the README images, notebook, dataset, and paper.

Extract the ZIP before uploading its contents.

## Git command line

Open a terminal in the extracted directory containing README.md.

~~~bash
git init -b main
git add .
git commit -m "Add transient stability prediction project"
git remote add origin https://github.com/YOUR_USERNAME/pso-xgboost-transient-stability.git
git push -u origin main
~~~

Replace YOUR_USERNAME with your account and authenticate through your normal Git or GitHub CLI login flow.

Official instructions:
https://docs.github.com/en/repositories/working-with-files/managing-files/adding-a-file-to-a-repository
