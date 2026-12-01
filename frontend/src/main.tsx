import { AppRecovery } from './AppRecovery'
import React from 'react'
import ReactDOM from 'react-dom/client'
import App from './App'
import './styles.css'
import './transactions-hero.css'

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <AppRecovery><App /></AppRecovery>
  </React.StrictMode>,
)
